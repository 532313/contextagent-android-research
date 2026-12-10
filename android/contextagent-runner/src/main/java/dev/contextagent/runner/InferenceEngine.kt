package dev.contextagent.runner

import android.content.Context
import com.geniex.sdk.GenieXSdk
import com.geniex.sdk.LlmWrapper
import com.geniex.sdk.VlmWrapper
import com.geniex.sdk.bean.*
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

class InferenceEngine(private val context:Context,private val log:(String)->Unit,private val cancelled:()->Boolean,private val progress:(String)->Unit) {
    @Volatile private var vlm:VlmWrapper?=null
    @Volatile private var llm:LlmWrapper?=null
    private var loaded=""
    private var loadedCompute=""
    private var capacity=0
    private var tokenizer:QwenTokenizer?=null
    private var mediaTokens=0
    var choice="qairt"
    var compute="npu"
    var architecture="single"
    var performanceMode=false
    val loadEvents=JSONArray()
    private fun config(dir:File)=JSONObject(File(dir,"genie_config.json").readText()).getJSONObject("dialog")
    private fun findObject(root:JSONObject,key:String):JSONObject? {
        root.optJSONObject(key)?.let{return it}
        for(name in root.keys()) root.optJSONObject(name)?.let { findObject(it,key)?.let { found -> return found } }
        return null
    }
    private fun load(id:String)=runBlocking {
        val unit=if(id in listOf("gguf","text-sft"))compute else "npu"
        if(loaded==id && loadedCompute==unit) return@runBlocking
        val start=System.nanoTime();val previous=loaded
        progress("model_load_begin:$id")
        log("模型加载开始 $id")
        close();NativeDiagnostics.attach(context,"before_sdk_init");GenieXSdk.getInstance().init(context)
        NativeDiagnostics.attach(context,"after_sdk_init")
        val dir=File(context.filesDir,"models/$id")
        if(id=="text-sft") {
            val manifest=JSONObject(File(dir,"export-manifest.json").readText())
            val modelConfig=JSONObject(File(dir,"config.json").readText())
            ModelRouting.validateExport(manifest.getString("status"),manifest.getString("base_repo"),manifest.getString("base_revision"),
                manifest.getString("variant"),manifest.getString("planner_protocol"),modelConfig.getString("model_type"),manifest.getString("quantization"))
            require(compute in listOf("cpu","gpu","npu")){"Unknown SFT compute unit"}
            capacity=2048
            llm=LlmWrapper.builder().llmCreateInput(LlmCreateInput(
                model_path=File(dir,"model-Q4_0.gguf").absolutePath,tokenizer_path=File(dir,"tokenizer.json").absolutePath,
                config=ModelConfig(nCtx=capacity,nBatch=128,nUBatch=64,
                    nThreads=if(performanceMode)4 else 8,nThreadsBatch=if(performanceMode)4 else 8,
                    nGpuLayers=if(compute=="cpu")0 else 29),
                runtime_id="llama_cpp",compute_unit=compute)).build().getOrThrow()
            tokenizer=QwenTokenizer(File(dir,"tokenizer.json"))
        } else if(id=="gguf") {
            capacity=4096
            vlm=VlmWrapper.builder().vlmCreateInput(VlmCreateInput(
                model_path=File(dir,"Qwen3-VL-4B-Instruct-Q4_0.gguf").absolutePath,
                mmproj_path=File(dir,"mmproj-F32.gguf").absolutePath,config=ModelConfig(nCtx=4096,nBatch=256,nUBatch=128),
                runtime_id="llama_cpp",compute_unit=compute)).build().getOrThrow()
        } else {
            val dialog=config(dir);capacity=dialog.getJSONObject("context").getInt("size")
            val shard=dialog.getJSONObject("engine").getJSONObject("model").getJSONObject("binary").getJSONArray("ctx-bins").getString(0)
            val weights=File(dir,shard);require(weights.isFile){"Missing model: $weights"}
            val options=ModelConfig(nCtx=0,nGpuLayers=0)
            if(id=="text-qairt") {
                llm=LlmWrapper.builder().llmCreateInput(LlmCreateInput(model_path=weights.absolutePath,
                    tokenizer_path=File(dir,"tokenizer.json").absolutePath,config=options,runtime_id="qairt",compute_unit="npu")).build().getOrThrow()
            } else {
                vlm=VlmWrapper.builder().vlmCreateInput(VlmCreateInput(model_path=weights.absolutePath,
                    config=options,runtime_id="qairt",compute_unit="npu")).build().getOrThrow()
                val pre=findObject(JSONObject(File(dir,"metadata.json").readText()),"vision_preprocessing") ?: error("Missing media budget metadata")
                mediaTokens=(pre.getInt("image_width")/pre.getInt("patch_size"))*(pre.getInt("image_height")/pre.getInt("patch_size"))/(pre.getInt("spatial_merge_size")*pre.getInt("spatial_merge_size"))
            }
            tokenizer=QwenTokenizer(File(dir,"tokenizer.json"))
        }
        loaded=id
        loadedCompute=unit
        loadEvents.put(JSONObject().put("from",previous).put("to",id).put("wall_ms",(System.nanoTime()-start)/1000000))
        log("模型已加载 $id/$unit · 上下文$capacity tokens")
        progress("model_load_end:$id")
    }
    private fun visionSignature():String {
        val dir=File(context.filesDir,"models/$choice")
        val identity=dir.walkTopDown().filter { it.isFile && (it.extension in listOf("bin","gguf","json","enc")) }
            .map { "${it.relativeTo(dir).path}:${it.length()}:${it.lastModified()}" }.sorted().joinToString("\n")
        require(identity.isNotBlank()) {"Vision model identity unavailable"}
        return java.security.MessageDigest.getInstance("SHA-256").digest(identity.toByteArray()).joinToString("") {"%02x".format(it)}
    }
    fun info()=JSONObject().put("name",if(choice=="qairt")"Qwen2.5-VL-7B QAIRT" else "Qwen3-VL-4B GGUF")
        .put("vision_model_signature",runCatching {visionSignature()}.getOrNull()?:JSONObject.NULL)
        .put("backend",choice+"/"+if(choice=="qairt")"npu" else compute).put("architecture",architecture)
        .put("text_model",if(architecture=="sft_split")"Qwen2.5-7B canonical SFT / llama_cpp" else if(architecture=="split")"Qwen3-4B / qairt" else JSONObject.NULL)
        .put("text_compute_requested",if(architecture=="sft_split")compute else if(architecture=="split")"npu" else JSONObject.NULL)
        .put("text_context_tokens",if(architecture=="sft_split")2048 else if(architecture=="split")4096 else JSONObject.NULL)
        .put("loaded",loaded).put("context_tokens",if(choice=="gguf")4096 else config(File(context.filesDir,"models/qairt")).getJSONObject("context").getInt("size"))
    fun complete(payload:String):String=runBlocking {
        val allStart=System.nanoTime()
        val obj=JSONObject(payload);val arr=obj.getJSONArray("messages")
        val hasImage=(0 until arr.length()).any{arr.getJSONObject(it).has("image") && !arr.getJSONObject(it).isNull("image")}
        val target=ModelRouting.target(architecture,choice,hasImage)
        val previousEvents=loadEvents.length()
        val guard=CancellationGuard(cancelled)
        var generationRequested=false
        try {
            guard.stage("model_load") { load(target) }
            val images=mutableListOf<String>()
            val vlmMessages=(0 until arr.length()).map { i ->
                val m=arr.getJSONObject(i);val content=mutableListOf<VlmContent>()
                if(m.has("image") && !m.isNull("image")) {
                    val path=m.getString("image");require(File(path).isFile){"Image missing: $path"}
                    images.add(path);content.add(VlmContent("image",path))
                }
                content.add(VlmContent("text",m.getString("content")));VlmChatMessage(m.getString("role"),content)
            }.toTypedArray()
            guard.checkpoint("chat_template:before")
            val formatted=if(llm!=null) {
                check(llm!!.reset()==0){"LLM reset failed"}
                val messages=(0 until arr.length()).map{val m=arr.getJSONObject(it);ChatMessage(m.getString("role"),m.getString("content"))}.toTypedArray()
                llm!!.applyChatTemplate(messages,null,false,true).getOrThrow().formattedText
            } else {
                check(vlm!!.reset()==0){"VLM reset failed"}
                vlm!!.applyChatTemplate(vlmMessages,null,false).getOrThrow().formattedText
            }
            val estimate=tokenizer?.count(formatted)?.plus(images.size*mediaTokens)
            val requested=obj.optInt("max_tokens",160)
            val available=if(estimate==null) requested else capacity-estimate-16
            if(available<24) return@runBlocking JSONObject().put("error","context_budget").put("estimated_input_tokens",estimate)
                .put("capacity",capacity).put("requested_output_tokens",requested).put("backend",loaded+"/"+loadedCompute).toString()
            val cap=minOf(requested,available)
            var generation=GenerationConfig(maxTokens=cap,samplerConfig=SamplerConfig(temperature=0.0f,seed=42))
            if(vlm!=null) generation=vlm!!.injectMediaPathsToConfig(vlmMessages,generation)
            val generationStart=System.nanoTime();val text=StringBuilder();var profile=JSONObject();var completed=false
            guard.checkpoint("generation:before")
            generationRequested=true
            progress("generation_begin:$loaded")
            val flow=if(llm!=null) llm!!.generateStreamFlow(formatted,generation) else vlm!!.generateStreamFlow(formatted,generation)
            flow.collect { event -> guard.checkpoint("generation:event");when(event) {
                is LlmStreamResult.Token -> text.append(event.text)
                is LlmStreamResult.Completed -> {
                    profile=JSONObject().put("ttft_ms",event.profile.ttftMs).put("prompt_ms",event.profile.promptTimeMs)
                        .put("decode_ms",event.profile.decodeTimeMs).put("prompt_tokens",event.profile.promptTokens)
                        .put("generated_tokens",event.profile.generatedTokens).put("stop_reason",event.profile.stopReason);completed=true
                }
                is LlmStreamResult.Error -> throw event.throwable
            } }
            guard.checkpoint("generation:after")
            progress("generation_end:$loaded")
            check(completed && text.isNotBlank()){"Generation incomplete or empty"}
            JSONObject().put("text",text.toString()).put("profile",profile).put("wall_ms",(System.nanoTime()-generationStart)/1000000)
                .put("formatted_prompt_sha256",java.security.MessageDigest.getInstance("SHA-256").digest(formatted.toByteArray(Charsets.UTF_8)).joinToString("") {"%02x".format(it)})
                .put("compute_unit_requested",loadedCompute)
                .put("offload_layers_requested",if(loaded=="text-sft") {if(loadedCompute=="cpu")0 else 29} else JSONObject.NULL)
                .put("host_threads_requested",if(loaded=="text-sft") {if(performanceMode)4 else 8} else JSONObject.NULL)
                .put("plugin_version",runCatching {GenieXSdk.getInstance().getPluginVersion(if(loaded in listOf("text-sft","gguf"))"llama_cpp" else "qairt")}.getOrNull()?:JSONObject.NULL)
                .put("generation_requested",generationRequested)
                .put("total_wall_ms",(System.nanoTime()-allStart)/1000000).put("model_loaded_this_call",loadEvents.length()>previousEvents)
                .put("backend",loaded+"/"+loadedCompute)
                .put("budget",JSONObject().put("capacity",capacity).put("estimated_input_tokens",estimate?:JSONObject.NULL)
                    .put("media_reserve_tokens",images.size*mediaTokens).put("safety_margin",16).put("requested_output",requested).put("effective_output",cap)
                    .put("method",if(tokenizer==null)"runtime-only (GGUF)" else "bundle byte-BPE + fixed media reserve"))
                .toString()
        } catch(t:Exception) {
            if(t is RunCancelled)progress("cancelled:${t.checkpoint}")
            if(t is RunCancelled && generationRequested)runCatching { vlm?.stopStream();llm?.stopStream() }
            if(loaded.isEmpty())close()
            JSONObject().put("error",t.toString()).put("backend",loaded).put("stage",obj.optString("phase"))
                .put("generation_requested",generationRequested).put("cancelled_stage",if(t is RunCancelled)t.checkpoint else JSONObject.NULL)
                .put("total_wall_ms",(System.nanoTime()-allStart)/1000000).toString()
        }
    }
    fun stop() {
        // Capture this run's wrappers before scheduling, so a late stop cannot target a later model.
        val currentVlm=vlm;val currentLlm=llm
        Thread { runCatching { runBlocking {currentVlm?.stopStream();currentLlm?.stopStream()} } }.start()
    }
    fun close() {vlm?.close();llm?.close();vlm=null;llm=null;loaded="";loadedCompute="";tokenizer=null;mediaTokens=0;capacity=0}
}
