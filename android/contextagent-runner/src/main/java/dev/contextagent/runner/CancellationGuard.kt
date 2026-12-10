package dev.contextagent.runner

import java.util.concurrent.CancellationException

class RunCancelled(val checkpoint:String):CancellationException("Cancelled at $checkpoint")

/** Native model loading may finish after stop; its result must not start another stage. */
class CancellationGuard(private val cancelled:()->Boolean) {
    fun checkpoint(stage:String) { if(cancelled())throw RunCancelled(stage) }
    fun <T> stage(name:String,operation:()->T):T {
        checkpoint("$name:before")
        val result=operation()
        checkpoint("$name:after")
        return result
    }
}
