package dev.contextagent.runner

/** Backend facts only. Prompts, generated answers and arbitrary model metadata are excluded. */
object NativeLogPolicy {
    fun keep(message:String):Boolean {
        if(message.contains("prompt_utf8:") || message.contains("full_text:") || message.contains("LlmGenerateInput"))return false
        if(!message.startsWith("[plugins/llama_cpp/src/") && !message.startsWith("[src/llm.cpp:"))return false
        val body=message.substringAfter("] ","")
        return body.startsWith("ggml-hex:") ||
            body.startsWith("ggml_opencl:") && (body.contains("device") || body.contains("Adreno") || body.contains("kernel cache")) ||
            body.startsWith("load_tensors:") && (body.contains("offload") || body.contains("model buffer")) ||
            body.startsWith("sched_reserve:") && body.contains("compute buffer") ||
            body.startsWith("llama_kv_cache:") && (body.contains("dev =") || body.contains("buffer size")) ||
            body.startsWith("[Optimise] model params:") || body.startsWith("LlmCreateInput(")
    }
}
