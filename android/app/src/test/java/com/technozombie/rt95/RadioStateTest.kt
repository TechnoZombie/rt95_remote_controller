package com.technozombie.rt95

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class RadioStateTest {
    @Test
    fun parsesServerSnapshotIncludingNulls() {
        val state = parseRadioState(
            JSONObject(
                """
                {"link":"connected","connection_text":"Connected","port":null,"vfo":"A",
                 "dual_watch":false,"memory_busy":false,
                 "screens":{
                   "A":{"channel":"005","cos":"ACTIVE","message":"m","details":{
                     "frequency_hz":439100000,"offset_hz":null,"duplex":"-","bandwidth":"25 kHz",
                     "power":"High","rx_tone":"Off","tx_tone":"Off","tx_disabled":false}},
                   "B":{"channel":"VFO","cos":"0","message":"Updating...","details":null}},
                 "settings_text":"s","identity_text":"i","memory_scan_text":"n",
                 "memories":[{"channel":5,"name":null},{"channel":31,"name":"ARST-U"}],
                 "active_memory":null,"last_command":"c","last_result":"r","activity":"a"}
                """
            )
        )
        assertNull(state.port)
        assertNull(state.activeMemory)
        assertEquals(439100000L, state.screenA.details?.frequencyHz)
        assertNull(state.screenA.details?.offsetHz)
        assertNull(state.screenB.details)
        assertEquals(listOf("CH005", "ARST-U"), state.memories.map { it.caption })
    }

    @Test
    fun acceptsBareHostsAndRejectsUrlsOrUnsendableTokens() {
        val valid = ServerSettings("192.168.1.20", 8095, "secret-token")
        assertEquals("http://192.168.1.20:8095/", valid.baseUrl().toString())
        assertNotNull(valid.copy(host = "raspberrypi.local").baseUrl())
        assertNull(valid.copy(host = "http://192.168.1.20").baseUrl())
        assertNull(valid.copy(host = "192.168.1.20:8095").baseUrl())
        assertNull(valid.copy(port = 70000).baseUrl())
        assertNull(valid.copy(token = "bad\ntoken").baseUrl())
    }
}
