package dev.contextagent.runner

import org.junit.Assert.*
import org.junit.Test

class ModelRoutingTest {
    @org.junit.Test fun automaticVisionCannotUseManualExperimentalPolicy() {
        org.junit.Assert.assertEquals("eager",ModelRouting.visionPolicy(true,"cached_eager"))
        org.junit.Assert.assertEquals("eager",ModelRouting.visionPolicy(true,"tool_first"))
        org.junit.Assert.assertEquals("cached_eager",ModelRouting.visionPolicy(false,"cached_eager"))
        org.junit.Assert.assertTrue(runCatching {ModelRouting.visionPolicy(false,"unknown")}.isFailure)
    }
    @Test fun sftKeepsVisionAndTextSeparate() {
        assertEquals("qairt",ModelRouting.target("sft_split","qairt",true))
        assertEquals("text-sft",ModelRouting.target("sft_split","qairt",false))
        assertEquals("text-qairt",ModelRouting.target("split","qairt",false))
        assertEquals("qairt",ModelRouting.target("single","qairt",false))
    }
    @Test fun incompatibleTaskAndModelAreRejected() {
        for((profile,arch,shots) in listOf(Triple("aligned","sft_split",0),Triple("sft","single",0),Triple("sft","sft_split",1))) {
            assertThrows(IllegalArgumentException::class.java) {ModelRouting.validate(profile,arch,shots)}
        }
        ModelRouting.validate("sft","sft_split",0)
        assertThrows(IllegalArgumentException::class.java) {ModelRouting.target("sft_split","gguf",false)}
    }
    @Test fun vlOrControlWeightsCannotMasqueradeAsCanonicalTextModel() {
        val args=listOf("completed","Qwen/Qwen2.5-7B-Instruct","a09a35458c702b33eeacc393d103063234e8bc28","canonical","canonical-sft-v1","qwen2","pure Q4_0")
        fun check(a:List<String>)=ModelRouting.validateExport(a[0],a[1],a[2],a[3],a[4],a[5],a[6])
        check(args)
        for((index,bad) in listOf(1 to "Qwen/Qwen2.5-VL-7B-Instruct",3 to "control",4 to "repository-control",5 to "qwen2_5_vl")) {
            assertThrows(IllegalArgumentException::class.java) {check(args.mapIndexed {i,v->if(i==index)bad else v})}
        }
    }
}
