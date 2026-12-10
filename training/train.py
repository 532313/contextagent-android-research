#!/usr/bin/env python3
"""Run the vendored factory, with inspectable checkpoints and graceful pause at optimizer steps."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import time
import traceback
import fcntl

root=Path(__file__).resolve().parents[1]
os.chdir(root)
os.environ.update(HF_HOME=str(root/'.cache/huggingface'),HF_HUB_OFFLINE='1',HF_HUB_DISABLE_IMPLICIT_TOKEN='1',
                  TOKENIZERS_PARALLELISM='false',WANDB_DISABLED='true',TRITON_CACHE_DIR=str(root/'.cache/triton'),
                  ZIG_GLOBAL_CACHE_DIR=str(root/'.cache/zig'))
if (root/'.tools/bin/cc').is_file():os.environ['CC']=str(root/'.tools/bin/cc')
p=argparse.ArgumentParser()
p.add_argument('--recipe', choices=['refinement-control-v2','refinement-canonical-v2'], required=True)
p.add_argument('--resume',type=Path)
p.add_argument('--pause-after-step',type=int)
p.add_argument('--fused-eval-loss',action='store_true')
a=p.parse_args()
cfg=json.loads((root/'training/configs'/(a.recipe+'.json')).read_text())
lock=(root/'training.lock').open('a')
try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
except BlockingIOError:raise SystemExit('Another project training process already holds the GPU job lock')
output=Path(cfg['output_dir']).resolve();output.mkdir(parents=True,exist_ok=True)
if a.resume:
    checkpoint=a.resume.resolve();assert checkpoint.parent==output.resolve() and (checkpoint/'trainer_state.json').is_file()
    cfg['resume_from_checkpoint']=str(checkpoint)
elif any(output.iterdir()):raise SystemExit('Nonempty output; explicit checkpoint resume or a new experiment is required')
assert (Path(cfg['model_name_or_path'])/'config.json').is_file(), 'Download the base model first'
cfg_digest=hashlib.sha256(json.dumps({k:v for k,v in cfg.items() if k!='resume_from_checkpoint'},sort_keys=True).encode()).hexdigest()
if a.fused_eval_loss:
    assert cfg.get('prediction_loss_only') and not cfg.get('predict_with_generate')
    cfg_digest=hashlib.sha256((cfg_digest+':project-fused-eval-v2').encode()).hexdigest()
control_dir=root/'control';control_dir.mkdir(exist_ok=True)
state_path=control_dir/(a.recipe+'.json')
state={'status':'starting','recipe':a.recipe,'pid':os.getpid(),'configuration_sha256':cfg_digest,'started_at_unix':time.time(),'resume':str(a.resume) if a.resume else None,'pause_requested':False}
state['controller_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
if a.recipe.startswith('refinement-'):
    data=Path(cfg['dataset_dir']);info=json.loads((data/'dataset_info.json').read_text())
    names=['split-manifest.json','manifest.json','dataset_info.json',info[cfg['dataset']]['file_name'],info[cfg['eval_dataset']]['file_name']]
    state['dataset_sha256']={name:hashlib.sha256((data/name).read_bytes()).hexdigest() for name in names}
if a.resume:
    old=json.loads(state_path.read_text());assert old['configuration_sha256']==cfg_digest
    if 'dataset_sha256' in state:assert old['dataset_sha256']==state['dataset_sha256'],'Resume dataset differs'
def save():
    tmp=state_path.with_suffix('.tmp');tmp.write_text(json.dumps(state,indent=2)+'\n');tmp.replace(state_path)
def pause(signum,frame):state['pause_requested']=True;state['pause_signal']=signum
signal.signal(signal.SIGUSR1,pause);signal.signal(signal.SIGTERM,pause);signal.signal(signal.SIGINT,pause)
save()
try:
    import torch
    from transformers import TrainerCallback
    from llamafactory.train.tuner import run_exp
    from llamafactory.hparams import get_train_args
    from llamafactory.extras.constants import QuantizationMethod
    from llamafactory.model import load_tokenizer,load_config
    from llamafactory.model.model_utils.quantization import configure_quantization
    assert torch.cuda.is_available()
    import bitsandbytes as bnb
    from transformers.integrations import validate_bnb_backend_availability
    assert validate_bnb_backend_availability(raise_exception=True)
    model_args,_,_,_,_=get_train_args(cfg)
    assert QuantizationMethod(model_args.quantization_method)==QuantizationMethod.BNB
    tokenizer=load_tokenizer(model_args)['tokenizer'];model_config=load_config(model_args);kw={}
    configure_quantization(model_config,tokenizer,model_args,kw)
    quant=kw.get('quantization_config');assert quant is not None and quant.load_in_4bit
    state['configured_quantization']={'load_in_4bit':quant.load_in_4bit,'type':quant.bnb_4bit_quant_type,'compute_dtype':str(quant.bnb_4bit_compute_dtype),'double_quant':quant.bnb_4bit_use_double_quant}
    state.update(torch=torch.__version__,cuda=torch.version.cuda,gpu=torch.cuda.get_device_name(),cuda_free_total=list(torch.cuda.mem_get_info()))
    class CheckpointObserver(TrainerCallback):
        def weight_hash(self,model):
            digest=hashlib.sha256();count=0;groups={key:hashlib.sha256() for key in ['lora_A','lora_B']}
            for name,param in model.named_parameters():
                if param.requires_grad:
                    count+=param.numel();raw=param.detach().float().cpu().contiguous().numpy().tobytes();digest.update(name.encode());digest.update(raw)
                    for key,h in groups.items():
                        if key in name:h.update(name.encode());h.update(raw)
            return digest.hexdigest(),count,{key:h.hexdigest() for key,h in groups.items()}
        def on_train_begin(self,args,trainer_state,control,model=None,**kwargs):
            import bitsandbytes as bnb
            quantized_modules=sum(isinstance(module,bnb.nn.Linear4bit) for module in model.modules())
            assert getattr(model,'is_loaded_in_4bit',False) and quantized_modules==196, 'Expected196 real4bit projection modules'
            base=model.get_base_model() if hasattr(model,'get_base_model') else model
            forward_module=base.forward.__module__
            if cfg.get('enable_liger_kernel'):assert forward_module.startswith('liger_kernel.'), 'Expected the actual Liger fused forward'
            if a.fused_eval_loss:
                from ubuntu_fused_eval import bind_fused_eval
                state['eval_loss_patch']=bind_fused_eval(model)
            state['forward_implementation']=forward_module
            initial,count,groups=self.weight_hash(model)
            assert count==20_185_088, 'Unexpected LoRA target coverage; do not silently change the experiment'
            if a.resume:
                saved=checkpoint/'adapter-state.json'
                expected=json.loads(saved.read_text())['adapter_sha256'] if saved.is_file() else old['final_adapter_sha256']
                assert initial==expected, 'Resumed weights differ from the saved checkpoint state'
            state.update(status='training',four_bit_linear_modules=quantized_modules,initial_adapter_sha256=initial,initial_group_sha256=groups,trainable_parameters=count,max_steps=trainer_state.max_steps,step=trainer_state.global_step)
            torch.cuda.reset_peak_memory_stats();save()
        def on_step_end(self,args,trainer_state,control,**kwargs):
            state.update(step=trainer_state.global_step,epoch=trainer_state.epoch,elapsed_s=time.time()-state['started_at_unix'],
                         peak_cuda_allocated_bytes=torch.cuda.max_memory_allocated(),peak_cuda_reserved_bytes=torch.cuda.max_memory_reserved())
            if (output/'PAUSE').exists():state['pause_requested']=True
            if a.pause_after_step and trainer_state.global_step>=a.pause_after_step:state['pause_requested']=True
            if state['pause_requested']:control.should_save=True;control.should_training_stop=True
            save();return control
        def on_log(self,args,trainer_state,control,logs=None,**kwargs):
            if logs:
                with (output/'metrics.jsonl').open('a') as stream:stream.write(json.dumps(dict(step=trainer_state.global_step,**logs))+'\n')
                if 'loss' in logs:
                    state['latest_loss']=logs['loss']
                    if not math.isfinite(float(logs['loss'])):
                        state['nonfinite_loss']=True;control.should_training_stop=True;control.should_save=True
                if 'grad_norm' in logs and not math.isfinite(float(logs['grad_norm'])):
                    state['nonfinite_loss']=True;control.should_training_stop=True;control.should_save=True
                save()
        def on_save(self,args,trainer_state,control,**kwargs):
            state['last_checkpoint']=str(output/('checkpoint-'+str(trainer_state.global_step)))
            if cfg.get('load_best_model_at_end'):
                digest,count,groups=self.weight_hash(kwargs['model'])
                (Path(state['last_checkpoint'])/'adapter-state.json').write_text(json.dumps(dict(adapter_sha256=digest,parameters=count,groups=groups),indent=2)+'\n')
            save()
        def on_evaluate(self,args,trainer_state,control,metrics=None,**kwargs):
            if metrics and 'eval_loss' in metrics:
                loss=float(metrics['eval_loss']);assert math.isfinite(loss),'Non-finite validation loss'
                state.setdefault('validation_history',[]).append(dict(step=trainer_state.global_step,loss=loss))
                state['peak_cuda_allocated_bytes']=torch.cuda.max_memory_allocated();save()
        def on_train_end(self,args,trainer_state,control,model=None,**kwargs):
            digest,count,groups=self.weight_hash(model);state.update(final_adapter_sha256=digest,adapter_changed=digest!=state['initial_adapter_sha256'],final_group_sha256=groups,groups_changed={key:value!=state['initial_group_sha256'][key] for key,value in groups.items()},best_model_checkpoint=trainer_state.best_model_checkpoint,best_metric=trainer_state.best_metric);save()
    run_exp(cfg,callbacks=[CheckpointObserver()])
    state.update(status='error' if state.get('nonfinite_loss') else 'paused' if state['pause_requested'] else 'completed',finished_at_unix=time.time());save()
except BaseException as exc:
    state.update(status='error',error_type=type(exc).__name__,error=str(exc)[:1500]);save()
    (output/'exception.txt').write_text(traceback.format_exc());raise
