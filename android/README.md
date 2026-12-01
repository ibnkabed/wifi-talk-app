# WiFi Talk for Android

The Android version of the phone app, with the same screen, features and protocol as the iPhone app in [`../ios`](../ios), talking to the same Windows companion in [`../windows`](../windows). Kotlin and Jetpack Compose, `minSdk 26`, `targetSdk 36`, no third-party package beyond AndroidX.

Build a debug APK with `./gradlew assembleDebug` (JDK 17). The release APK is signed with the author's key, which is not in the repository. GitHub Actions builds it and runs its UI tests in an emulator against `tests/mock_companion.py` on every push.
