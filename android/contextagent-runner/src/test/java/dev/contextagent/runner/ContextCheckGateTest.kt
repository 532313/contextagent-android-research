package dev.contextagent.runner

import org.junit.Assert.*
import org.junit.Test

class ContextCheckGateTest {
    @Test fun suppressedChecksDoNotConsumeAnEvent() {
        val gate=ContextCheckGate()
        assertFalse(gate.admit("event",0,false,false,false))
        assertFalse(gate.admit("event",0,true,true,false))
        assertFalse(gate.admit("event",0,true,false,true))
        assertFalse(gate.admit(null,0,true,false,false))
        assertTrue(gate.admit("event",0,true,false,false))
    }
    @Test fun noOverlapOrRepeatedInactiveEvent() {
        val gate=ContextCheckGate()
        assertTrue(gate.admit("quiet",0,true,false,false))
        assertFalse(gate.admit("new",1,true,false,false))
        gate.complete(2,false)
        assertFalse(gate.admit("quiet",999_999,true,false,false))
        assertTrue(gate.admit("new",3,true,false,false))
    }
    @Test fun activeNoticeStartsCooldownAndDoesNotConsumeDeferredEvent() {
        val gate=ContextCheckGate(100)
        assertTrue(gate.admit("first",0,true,false,false));gate.complete(10,true)
        assertFalse(gate.admit("next",109,true,false,false))
        assertTrue(gate.admit("next",110,true,false,false));gate.complete(111,false)
        assertTrue(gate.admit("third",112,true,false,false))
    }
    @Test fun explicitResetAllowsANewSession() {
        val gate=ContextCheckGate()
        assertTrue(gate.admit("same",0,true,false,false));gate.complete(1,true)
        gate.reset();assertTrue(gate.admit("same",2,true,false,false))
    }
}
