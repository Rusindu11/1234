plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.cryptoai.pro"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.cryptoai.pro"
        minSdk = 24
        targetSdk = 34
        versionCode = 10
        versionName = "1.0.0"
    }

    buildTypes {
        // Debug builds are signed with the standard Android debug key.
        // The resulting app-debug.apk can be installed directly on any
        // Android 7.0+ device for personal use.
        debug {
            isMinifyEnabled = false
        }
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
            excludes += "META-INF/*.kotlin_module"
        }
    }

    // AGP 8 disables BuildConfig generation by default; the bridge reports
    // version info from it, so switch it back on.
    buildFeatures {
        buildConfig = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.webkit:webkit:1.11.0")
}
