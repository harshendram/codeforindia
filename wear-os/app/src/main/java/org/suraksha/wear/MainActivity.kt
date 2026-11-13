package org.suraksha.wear

import android.Manifest
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import org.suraksha.wear.ui.SurakshaWatchScreen

class MainActivity : ComponentActivity() {
    private val viewModel: SurakshaViewModel by viewModels()

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { /* no-op */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Keep the screen awake while she is talking to Suraksha.
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val perms = mutableListOf(
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.BODY_SENSORS,
            Manifest.permission.ACTIVITY_RECOGNITION,
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            perms += "android.permission.HIGH_SAMPLING_RATE_SENSORS"
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            // Without this the fall notification cannot raise the watch face by itself.
            perms += Manifest.permission.POST_NOTIFICATIONS
        }
        permissionLauncher.launch(perms.toTypedArray())
        viewModel.start()

        setContent {
            val state by viewModel.state.collectAsState()
            SurakshaWatchScreen(
                state = state,
                onCheckIn = viewModel::checkIn,
                onSendNow = viewModel::sendNow,
                onImOkay = viewModel::imOkay,
                onSimulateFall = viewModel::simulateFall,
            )
        }
    }
}
