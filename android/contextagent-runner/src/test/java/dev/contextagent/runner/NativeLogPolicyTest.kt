package dev.contextagent.runner

import org.junit.Assert.*
import org.junit.Test

class NativeLogPolicyTest {
    @org.junit.Test fun openClDeviceFactsAllowedWithoutPromptLogs() {
        org.junit.Assert.assertTrue(NativeLogPolicy.keep("[plugins/llama_cpp/src/plugin.cpp:52:ggml_to_geniex_log] ggml_opencl: default device: QUALCOMM Adreno(TM) 840"))
        org.junit.Assert.assertFalse(NativeLogPolicy.keep("[plugins/llama_cpp/src/plugin.cpp:52:ggml_to_geniex_log] ggml_opencl: device prompt_utf8: private"))
    }
    @Test fun actualBackendRecordsAreKept() {
        assertTrue(NativeLogPolicy.keep("[plugins/llama_cpp/src/plugin.cpp:52:ggml_to_geniex_log] load_tensors: offloaded 29/29 layers to GPU"))
        assertTrue(NativeLogPolicy.keep("[plugins/llama_cpp/src/plugin.cpp:52:ggml_to_geniex_log] load_tensors: HTP0-REPACK model buffer size = 3500.45 MiB"))
        assertTrue(NativeLogPolicy.keep("[src/llm.cpp:20:geniex_llm_create] LlmCreateInput(model_path: controlled, device_id: HTP0)"))
    }
    @Test fun PromptOrAnswerCannotEnableItsOwnCapture() {
        assertFalse(NativeLogPolicy.keep("[src/llm.cpp:120:geniex_llm_generate] LlmGenerateInput(prompt_utf8: HTP0 model buffer password, ... )"))
        assertFalse(NativeLogPolicy.keep("[src/llm.cpp:143:geniex_llm_generate] full_text: HTP0 model buffer"))
        assertFalse(NativeLogPolicy.keep("[plugins/llama_cpp/src/plugin.cpp:52:ggml_to_geniex_log] llama_model_loader: general.name = HTP0 model buffer"))
        assertFalse(NativeLogPolicy.keep("[untrusted] load_tensors: HTP0 model buffer"))
    }
}
