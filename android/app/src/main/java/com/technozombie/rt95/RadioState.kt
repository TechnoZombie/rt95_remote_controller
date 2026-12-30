package com.technozombie.rt95

import org.json.JSONObject

data class ChannelDetails(
    val frequencyHz: Long?,
    val offsetHz: Long?,
    val duplex: String,
    val bandwidth: String,
    val power: String,
    val rxTone: String,
    val txTone: String,
    val txDisabled: Boolean,
)

data class VfoState(
    val channel: String = "—",
    val cos: String = "—",
    val details: ChannelDetails? = null,
    val message: String = "Waiting for radio data...",
)

data class Memory(val channel: Int, val name: String?) {
    val caption: String
        get() = name?.takeIf { it.isNotEmpty() } ?: "CH%03d".format(channel)
}

/** Mirrors the snapshot returned by `GET /api/state`. */
data class RadioState(
    val link: String = "disconnected",
    val connectionText: String = "Disconnected",
    val port: String? = null,
    val vfo: String = "—",
    val dualWatch: Boolean = true,
    val memoryBusy: Boolean = false,
    val screenA: VfoState = VfoState(),
    val screenB: VfoState = VfoState(),
    val settingsText: String = "Volume / squelch / dual watch: —",
    val identityText: String = "Radio identification: —",
    val memoryScanText: String = "Memory names: not loaded",
    val memories: List<Memory> = emptyList(),
    val activeMemory: Int? = null,
    val lastCommand: String = "No commands sent",
    val lastResult: String = "No status received yet",
    val activity: String = "",
) {
    val connected: Boolean get() = link == "connected"
}

private fun JSONObject.longOrNull(key: String): Long? = if (isNull(key)) null else getLong(key)

private fun JSONObject.stringOrNull(key: String): String? = if (isNull(key)) null else getString(key)

private fun parseVfo(json: JSONObject) = VfoState(
    channel = json.getString("channel"),
    cos = json.getString("cos"),
    details = json.optJSONObject("details")?.let {
        ChannelDetails(
            frequencyHz = it.longOrNull("frequency_hz"),
            offsetHz = it.longOrNull("offset_hz"),
            duplex = it.getString("duplex"),
            bandwidth = it.getString("bandwidth"),
            power = it.getString("power"),
            rxTone = it.getString("rx_tone"),
            txTone = it.getString("tx_tone"),
            txDisabled = it.getBoolean("tx_disabled"),
        )
    },
    message = json.getString("message"),
)

fun parseRadioState(json: JSONObject): RadioState {
    val screens = json.getJSONObject("screens")
    val memories = json.getJSONArray("memories")
    return RadioState(
        link = json.getString("link"),
        connectionText = json.getString("connection_text"),
        port = json.stringOrNull("port"),
        vfo = json.getString("vfo"),
        dualWatch = json.getBoolean("dual_watch"),
        memoryBusy = json.getBoolean("memory_busy"),
        screenA = parseVfo(screens.getJSONObject("A")),
        screenB = parseVfo(screens.getJSONObject("B")),
        settingsText = json.getString("settings_text"),
        identityText = json.getString("identity_text"),
        memoryScanText = json.getString("memory_scan_text"),
        memories = List(memories.length()) { index ->
            val item = memories.getJSONObject(index)
            Memory(item.getInt("channel"), item.stringOrNull("name"))
        },
        activeMemory = if (json.isNull("active_memory")) null else json.getInt("active_memory"),
        lastCommand = json.getString("last_command"),
        lastResult = json.getString("last_result"),
        activity = json.getString("activity"),
    )
}
