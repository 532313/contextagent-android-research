def merge_with_proof(model):
    import torch
    base=model.get_base_model()
    layers=[(name,m) for name,m in base.named_modules() if hasattr(m,'lora_A') and 'default' in m.lora_A]
    assert len(layers)>=2
    expected={};proof=[]
    for name,layer in [layers[0],layers[-1]]:
        weight=layer.get_base_layer().weight.detach()
        assert weight.device.type=='cpu' and weight.dtype==torch.bfloat16
        a=layer.lora_A['default'].weight.detach().float()
        b=layer.lora_B['default'].weight.detach().float()
        reference=(weight.float()+(b@a)*layer.scaling['default']).to(weight.dtype)
        expected[name]=reference
        proof.append(dict(module=name,shape=list(weight.shape),changed_elements=int(torch.count_nonzero(reference!=weight)),
                          reference='Independent FP32 W + (B @ A)*scale, rounded to BF16'))
    merged=model.merge_and_unload(safe_merge=True)
    assert not any('lora_' in name for name,_ in merged.named_parameters())
    for row in proof:
        assert torch.equal(merged.get_submodule(row['module']).weight,expected[row['module']]),row['module']
        assert row['changed_elements']>0,'Selected adapter did not alter representative base weights'
    return merged,proof
