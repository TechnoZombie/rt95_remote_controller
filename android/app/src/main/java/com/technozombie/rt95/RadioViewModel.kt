package com.technozombie.rt95

import android.app.Application
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException

private const val POLL_MILLIS = 700L

class RadioViewModel(application: Application) : AndroidViewModel(application) {
    private val preferences = application.getSharedPreferences("rt95", Context.MODE_PRIVATE)

    var settings by mutableStateOf(
        ServerSettings(
            preferences.getString("host", "").orEmpty(),
            preferences.getInt("port", DEFAULT_PORT),
            preferences.getString("token", "").orEmpty(),
        )
    )
        private set
    var theme by mutableStateOf(preferences.getString("theme", "Amber").orEmpty())
        private set
    var radio by mutableStateOf(RadioState())
        private set
    var ports by mutableStateOf(emptyList<SerialPortInfo>())
        private set
    var selectedPort by mutableStateOf<SerialPortInfo?>(null)
    /** Why the server cannot be used, or null while it is answering. */
    var serverError by mutableStateOf<String?>("Connecting to the server...")
        private set
    var commandError by mutableStateOf<String?>(null)
        private set

    private var api: RadioApi? = createApi()

    private class Command(val api: RadioApi, val path: String, val body: JSONObject)

    // A single consumer keeps key presses in the order they were made.
    private val commands = Channel<Command>(capacity = 32)

    init {
        viewModelScope.launch {
            for (command in commands) {
                if (command.api !== api) continue
                try {
                    command.api.send(command.path, command.body)
                    commandError = null
                } catch (error: IOException) {
                    reportCommandFailure(error)
                } catch (error: JSONException) {
                    reportCommandFailure(error)
                }
            }
        }
    }

    private fun reportCommandFailure(error: Exception) {
        // Later keys depended on this one, so they must not be sent.
        while (commands.tryReceive().isSuccess) Unit
        commandError = "Command failed: ${error.message}. Check the radio before repeating it."
    }

    private fun createApi(): RadioApi? = settings.baseUrl()?.let { RadioApi(it, settings.token) }

    fun saveSettings(value: ServerSettings) {
        settings = value
        preferences.edit {
            putString("host", value.host)
            putInt("port", value.port)
            putString("token", value.token)
        }
        api = createApi()
        radio = RadioState()
        ports = emptyList()
        selectedPort = null
        commandError = null
        serverError = "Connecting to the server..."
    }

    fun selectTheme(value: String) {
        theme = value
        preferences.edit { putString("theme", value) }
    }

    /** Polls until cancelled; run it only while the screen is visible. */
    suspend fun poll() {
        while (true) {
            val current = api
            if (current == null) {
                serverError = "Set the server address and access token."
            } else {
                try {
                    val state = current.state()
                    val needPorts = serverError != null || ports.isEmpty()
                    if (current === api) {
                        radio = state
                        serverError = null
                    }
                    if (needPorts) loadPorts(current)
                } catch (error: CancellationException) {
                    throw error
                } catch (error: Exception) {
                    if (current === api) {
                        // Old readings must not look live while the server is unreachable.
                        radio = RadioState()
                        serverError = "Server unavailable: ${error.message}"
                    }
                }
            }
            delay(POLL_MILLIS)
        }
    }

    private suspend fun loadPorts(current: RadioApi) {
        val found = current.ports()
        if (current !== api) return
        ports = found
        val wanted = selectedPort?.device ?: radio.port
        selectedPort = found.firstOrNull { it.device == wanted } ?: found.firstOrNull()
    }

    fun refreshPorts() {
        val current = api ?: return
        viewModelScope.launch {
            try {
                loadPorts(current)
                commandError = null
            } catch (error: IOException) {
                commandError = "Could not list serial ports: ${error.message}"
            } catch (error: JSONException) {
                commandError = "Could not list serial ports: ${error.message}"
            }
        }
    }

    private fun send(path: String, body: JSONObject = JSONObject()) {
        val current = api ?: return
        if (serverError == null) commands.trySend(Command(current, path, body))
    }

    fun connect() {
        val port = selectedPort ?: return
        send("connect", JSONObject().put("port", port.device))
    }

    fun disconnect() = send("disconnect")

    fun sendKey(key: String) = send("key", JSONObject().put("key", key))

    fun toggleVfo() = send("vfo/toggle")

    fun requestStatus() = send("status")

    fun stepMemory(direction: Int) = send("memory/step", JSONObject().put("direction", direction))

    fun selectMemory(channel: Int) = send("memory/select", JSONObject().put("channel", channel))
}
