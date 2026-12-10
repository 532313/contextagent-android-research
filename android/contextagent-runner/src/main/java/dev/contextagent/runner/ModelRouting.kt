package dev.contextagent.runner

/** Keep the trained text protocol separate from both vision and ordinary JSON planning. */
object ModelRouting {
    fun visionPolicy(automatic:Boolean,requested:String):String {
        if(automatic)return "eager"
        require(requested in listOf("eager","cached_eager","tool_first")){"Unknown visual policy"}
        return requested
    }
    fun target(architecture:String,choice:String,hasImage:Boolean):String = when(architecture) {
        "single" -> choice
        "split" -> if(hasImage) choice else "text-qairt"
        "sft_split" -> { require(choice=="qairt") { "SFT视觉分工需要7B QAIRT视觉模型" };if(hasImage) "qairt" else "text-sft" }
        else -> error("Unknown model architecture")
    }
    fun validate(profile:String,architecture:String,fewshot:Int) {
        require((profile=="sft")== (architecture=="sft_split")) { "SFT模式必须使用专用文本模型和训练协议" }
        require(profile!="sft" || fewshot==0) { "SFT模式不使用少样本示例" }
    }
    fun validateExport(status:String,repo:String,revision:String,variant:String,protocol:String,modelType:String,quantization:String) {
        require(status=="completed" && repo=="Qwen/Qwen2.5-7B-Instruct" &&
            revision=="a09a35458c702b33eeacc393d103063234e8bc28" && variant=="canonical" &&
            protocol=="canonical-sft-v1" && modelType=="qwen2" && quantization=="pure Q4_0") {
            "SFT模型文件与固定文本训练协议不匹配"
        }
    }
}
