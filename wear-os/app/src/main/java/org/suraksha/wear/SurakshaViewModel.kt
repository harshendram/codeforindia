package org.suraksha.wear

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import kotlinx.coroutines.flow.StateFlow
import org.suraksha.wear.suraksha.SurakshaBrain
import org.suraksha.wear.suraksha.SurakshaState
import org.suraksha.wear.suraksha.SurakshaWatchService

/**
 * The watch face's view of Suraksha.
 *
 * Everything that matters — fall detection, the spoken conversation, the reminders Suraksha says
 * first — runs in [SurakshaBrain], owned by a foreground service, so it keeps going when this screen
 * is destroyed. This class only forwards her taps and exposes the brain's state to the face.
 */
class SurakshaViewModel(app: Application) : AndroidViewModel(app) {
    val state: StateFlow<SurakshaState> = SurakshaBrain.state

    fun start() {
        SurakshaWatchService.start(getApplication())
        SurakshaBrain.start(getApplication())
    }

    fun checkIn() = SurakshaBrain.checkIn()

    fun sendNow() = SurakshaBrain.sendNow()

    fun imOkay() {
        SurakshaBrain.imOkay()
        SurakshaWatchService.clearFallScreen(getApplication())
    }

    /** For demonstrations where a physical drop is impractical; identical to a detected fall. */
    fun simulateFall() = SurakshaBrain.triggerFall()
}
