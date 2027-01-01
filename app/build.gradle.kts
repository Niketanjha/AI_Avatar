plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.example.avatar"
    compileSdk {
        version = release(36) {
            minorApiLevel = 1
        }
    }

    defaultConfig {
        applicationId = "com.example.avatar"
        minSdk = 29
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        ndk {
            abiFilters += "arm64-v8a"
        }

        // Where the Duix model zips are served from. Dev: local HTTP server
        // on PC port 8001, reached via `adb reverse tcp:8000 tcp:8001` (the
        // backend owns PC port 8000). Later: CDN base URL.
        buildConfigField(
            "String",
            "MODEL_BASE_URL",
            "\"${providers.gradleProperty("modelBaseUrl").getOrElse("http://127.0.0.1:8000")}\"",
        )

        // Where the AvatarLLM backend (backend/ in this repo) is reached.
        // Dev: `adb reverse tcp:8080 tcp:8000` maps this to the backend on
        // the PC. Wi-Fi or hosted: -PbrainBaseUrl=http://<host>:<port>.
        // The app holds no model API key; the backend does.
        buildConfigField(
            "String",
            "BRAIN_BASE_URL",
            "\"${providers.gradleProperty("brainBaseUrl").getOrElse("http://127.0.0.1:8080")}\"",
        )
    }

    buildTypes {
        release {
            optimization {
                enable = false
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    packaging {
        resources {
            excludes += "META-INF/DEPENDENCIES"
            excludes += "META-INF/LICENSE*"
            excludes += "META-INF/NOTICE*"
            excludes += "META-INF/INDEX.LIST"
        }
    }
}

dependencies {
    implementation(project(":duix-sdk"))
    implementation(files("libs/sherpa-onnx-static-link-onnxruntime-1.13.4.aar"))
    implementation(libs.okhttp)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.graphics)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    testImplementation(libs.junit)
    testImplementation(libs.okhttp.mockwebserver)
    // android.jar's org.json is stubs only on the JVM; this is the real one.
    testImplementation(libs.json)
    androidTestImplementation(platform(libs.androidx.compose.bom))
    androidTestImplementation(libs.androidx.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
    debugImplementation(libs.androidx.compose.ui.tooling)
}