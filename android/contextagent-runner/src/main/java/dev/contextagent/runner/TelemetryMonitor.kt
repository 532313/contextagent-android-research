package dev.contextagent.runner

import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.json.JSONObject

/** One-second whole-device/process samples; this is not an NPU energy profiler. */
class TelemetryMonitor(private val tools:DeviceTools,private val file:File) {
    private val executor=Executors.newSingleThreadScheduledExecutor()
    init {
        executor.scheduleAtFixedRate({
            val row=try {tools.snapshot()} catch(t:Exception) {JSONObject().put("sampling_error",t.toString()).toString()}
            file.appendText(row+"\n")
        },0,1,TimeUnit.SECONDS)
    }
    fun close() {executor.shutdownNow();executor.awaitTermination(2,TimeUnit.SECONDS)}
}
