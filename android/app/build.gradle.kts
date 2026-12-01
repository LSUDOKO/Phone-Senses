plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// 10.0.2.2 is the host machine as seen from the emulator. Release builds must use https (Api.kt refuses http).
val backendUrl = providers.gradleProperty("phonesenses.backendUrl").getOrElse("http://10.0.2.2:8000")
// Only for the end-to-end UI test, which plays the family member's WhatsApp replies against a dev backend.
val webhookSecret = providers.gradleProperty("phonesenses.webhookSecret").getOrElse("")
// Only for testing the payment-app warning on an emulator without a UPI app (e.g. com.android.chrome). Empty by default.
val testPaymentApp = providers.gradleProperty("phonesenses.testPaymentApp").getOrElse("")
// Optional Google sign-in: the OAuth "Web application" client ID (DEPLOY_FREE.md step 4). Empty = no Google button.
val googleWebClientId = providers.gradleProperty("phonesenses.googleWebClientId").getOrElse("")

android {
    namespace = "app.phonesenses"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.phonesenses"
        minSdk = 29          // call screening for non-contacts (RoleManager) arrived in Android 10
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        buildConfigField("String", "BACKEND_URL", "\"$backendUrl\"")
        buildConfigField("String", "TEST_PAYMENT_APP", "\"$testPaymentApp\"")
        buildConfigField("String", "GOOGLE_WEB_CLIENT_ID", "\"$googleWebClientId\"")
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        testInstrumentationRunnerArguments["webhookSecret"] = webhookSecret
    }
    buildTypes {
        release {
            isMinifyEnabled = true          // R8: shrink, optimise, obfuscate
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.3")
    implementation(platform("androidx.compose:compose-bom:2024.06.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    // On-device text recognition: screenshots never leave the phone. Bundled models, no download at runtime.
    implementation("com.google.mlkit:text-recognition:16.0.1")
    implementation("com.google.mlkit:text-recognition-devanagari:16.0.1")
    // SMS Retriever: reads our sign-in SMS without the READ_SMS permission.
    implementation("com.google.android.gms:play-services-auth-api-phone:18.0.2")
    // Optional Google sign-in (Credential Manager); unused unless a web client ID is configured.
    implementation("androidx.credentials:credentials:1.3.0")
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")
    implementation("com.google.android.libraries.identity.googleid:googleid:1.1.1")

    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:rules:1.6.1")
    androidTestImplementation(platform("androidx.compose:compose-bom:2024.06.00"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
