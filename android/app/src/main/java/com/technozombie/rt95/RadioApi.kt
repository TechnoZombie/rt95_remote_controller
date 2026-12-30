package com.technozombie.rt95

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

const val DEFAULT_PORT = 8095

data class ServerSettings(
    val host: String = "",
    val port: Int = DEFAULT_PORT,
    val token: String = "",
) {
    /** Null when the settings are incomplete or the address is not a bare host name or IP. */
    fun baseUrl(): HttpUrl? {
        if (host.isBlank() || port !in 1..65535 || token.isBlank()) return null
        if (token.any { it.code !in 33..126 }) return null
        return try {
            HttpUrl.Builder().scheme("http").host(host.trim()).port(port).build()
        } catch (_: IllegalArgumentException) {
            null
        }
    }
}

data class SerialPortInfo(val device: String, val description: String) {
    val label: String get() = "$device — $description"
}

class RadioApi(private val baseUrl: HttpUrl, private val token: String) {
    // Never retry: keys such as A/B are toggles, so a repeat would undo the command.
    private val client = OkHttpClient.Builder()
        .connectTimeout(4, TimeUnit.SECONDS)
        .readTimeout(8, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false)
        .followRedirects(false)
        .build()

    suspend fun state(): RadioState = parseRadioState(call("state"))

    suspend fun ports(): List<SerialPortInfo> {
        val ports = call("ports").getJSONArray("ports")
        return List(ports.length()) {
            val item = ports.getJSONObject(it)
            SerialPortInfo(item.getString("device"), item.getString("description"))
        }
    }

    suspend fun send(path: String, body: JSONObject = JSONObject()) {
        call(path, body)
    }

    private suspend fun call(path: String, body: JSONObject? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val url = baseUrl.newBuilder().addPathSegments("api/$path").build()
            val request = Request.Builder().url(url).header("Authorization", "Bearer $token")
            if (body != null) {
                request.post(body.toString().toRequestBody("application/json".toMediaType()))
            }
            client.newCall(request.build()).execute().use { response ->
                val text = response.body?.string().orEmpty()
                if (!response.isSuccessful) {
                    val error = runCatching { JSONObject(text).getString("error") }.getOrNull()
                    throw IOException(error ?: "Server error ${response.code}")
                }
                JSONObject(text)
            }
        }
}
