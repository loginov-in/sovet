plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
val productionHost = "sovet.my1409.ru"
val stagingHost = providers.gradleProperty("sovetStagingHost").orElse(productionHost).get()
require(stagingHost.matches(Regex("[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+"))) {
    "sovetStagingHost must be a DNS name without a scheme, port or path"
}
android {
    namespace = "ru.my1409.sovet"
    compileSdk = 35
    defaultConfig {
        applicationId = "ru.my1409.sovet"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "0.2.0"
    }
    flavorDimensions += "server"
    productFlavors {
        create("production") {
            dimension = "server"
            buildConfigField("String", "SOVET_ORIGIN", "\"https://$productionHost\"")
            manifestPlaceholders["sovetHost"] = productionHost
            manifestPlaceholders["sovetLabel"] = "SOVET"
        }
        create("staging") {
            dimension = "server"
            applicationIdSuffix = ".staging"
            versionNameSuffix = "-test"
            buildConfigField("String", "SOVET_ORIGIN", "\"https://$stagingHost\"")
            manifestPlaceholders["sovetHost"] = stagingHost
            manifestPlaceholders["sovetLabel"] = "SOVET Проверка"
        }
    }
    buildFeatures { compose = true; buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("net.openid:appauth:0.11.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
