package dev.contextagent.runner

import org.junit.Assert.*
import org.junit.Test

class ContextSignalsTest {
    @Test fun noContentReadBeforeAllUserSelectionGates() {
        val buffer=ContextSignalBuffer();var reads=0
        fun attempt(pkg:String,enabled:Boolean,foreground:Boolean)=buffer.offerNotification(pkg,"id",enabled,foreground,setOf("selected"),0,0){ reads++;"synthetic" }
        assertFalse(attempt("selected",false,true))
        assertFalse(attempt("selected",true,false))
        assertFalse(attempt("unselected",true,true));assertEquals(0,reads)
        assertTrue(attempt("selected",true,true));assertEquals(1,reads)
    }
    @Test fun repeatsDoNotRefreshExpiryAndChangedNoticeReplacesOld() {
        val b=ContextSignalBuffer(100)
        assertTrue(b.offer("n","notification","app","old",1000,0))
        assertFalse(b.offer("n","notification","app","old",1050,50))
        assertEquals(0L,b.snapshot(99).single().elapsedMs)
        assertTrue(b.snapshot(100).isEmpty())
        b.offer("n","notification","app","old",1100,100)
        assertTrue(b.offer("n","notification","app","new",1110,110))
        assertEquals("new",b.snapshot(110).single().text)
    }
    @Test fun buffersAreBoundedOrderedAndExplicitlyTruncated() {
        val b=ContextSignalBuffer(maxEntries=2)
        b.offer("1","audio","user","first",0,0)
        b.offer("2","notification","app","second",1,1)
        b.offer("3","audio","user","x".repeat(300),2,2)
        val rows=b.snapshot(2)
        assertEquals(listOf("2","3"),rows.map { it.id })
        assertEquals(240,rows.last().text.length);assertTrue(rows.last().truncated)
    }
    @Test fun disablingOneSourceKeepsOtherUserInput() {
        val b=ContextSignalBuffer()
        b.offer("1","audio","user","hello\n world",0,0)
        b.offer("2","notification","app","message",0,0)
        b.clear("notification")
        assertEquals("hello world",b.snapshot(1).single().text)
        b.clear();assertTrue(b.snapshot(1).isEmpty())
    }
    @Test fun verificationNoticesAreNotRetained() {
        val b=ContextSignalBuffer()
        assertFalse(b.offerNotification("selected","n",true,true,setOf("selected"),0,0){ "Verification code: TEST" })
        assertTrue(b.snapshot(0).isEmpty())
    }
    @Test fun fixtureCleanupKeepsOtherOriginsAndSpeech() {
        val b=ContextSignalBuffer()
        b.offer("a","audio","user","speech",0,0)
        b.offer("n1","notification","self","fixture",0,0)
        b.offer("n2","notification","another-selected-source","message",0,0)
        b.clear("notification","self")
        assertEquals(listOf("a","n2"),b.snapshot(1).map { it.id })
    }
}
