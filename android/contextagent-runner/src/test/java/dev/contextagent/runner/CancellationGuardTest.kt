package dev.contextagent.runner

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import org.junit.Assert.*
import org.junit.Test

class CancellationGuardTest {
    @Test fun stopBeforeLoadingDoesNotAllocateModel() {
        val guard=CancellationGuard { true };var loaded=false
        try { guard.stage("model_load") {loaded=true};fail("Load must be rejected") }
        catch(error:RunCancelled) {assertEquals("model_load:before",error.checkpoint)}
        assertFalse(loaded)
    }
    @Test fun stopWhileNativeLoaderIsBlockedNeverStartsGeneration() {
        val stopped=AtomicBoolean(false);val started=CountDownLatch(1);val release=CountDownLatch(1)
        val generated=AtomicBoolean(false);val cleaned=AtomicBoolean(false);val error=AtomicReference<Throwable?>()
        val thread=Thread {
            try {
                val guard=CancellationGuard {stopped.get()}
                guard.stage("model_load") {started.countDown();check(release.await(3,TimeUnit.SECONDS))}
                generated.set(true)
            } catch(failure:Throwable) {error.set(failure)} finally {cleaned.set(true)}
        }
        thread.start()
        try {assertTrue(started.await(3,TimeUnit.SECONDS));stopped.set(true)}
        finally {release.countDown();thread.join(3_000)}
        assertFalse(thread.isAlive);assertFalse(generated.get());assertTrue(cleaned.get())
        assertTrue(error.get() is RunCancelled);assertEquals("model_load:after",(error.get() as RunCancelled).checkpoint)
    }
    @Test fun stopBeforeReturningNativeResultRejectsStaleText() {
        var stopped=false;var published=false
        try {
            CancellationGuard {stopped}.stage("generation") {stopped=true;"stale reply"}
            published=true;fail("Cancelled native result must not be published")
        } catch(error:RunCancelled) {assertEquals("generation:after",error.checkpoint)}
        assertFalse(published)
    }
    @Test fun runningPipelinePreservesItsResult() {
        val guard=CancellationGuard {false};val calls=mutableListOf<String>()
        guard.stage("model_load") {calls.add("load")}
        guard.checkpoint("generation:before");calls.add("generate")
        val result=guard.stage("result") {"reply"}
        assertEquals(listOf("load","generate"),calls);assertEquals("reply",result)
    }
}
