/*
 * Wi-Fi CSI Recording Studio transmitter.
 * Target: ESP32-WROOM-32 or ESP32-S3; Arduino-ESP32 core 3.x.
 * Broadcast ESP-NOW action frames at 100 target packets/s, 6 Mbps 802.11g.
 * A Nexmon-patched Pi listens passively; it is NOT an ESP-NOW paired peer.
 * See docs/HARDWARE_SETUP.md before flashing and collecting data.
 */
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_idf_version.h>
#include <esp_arduino_version.h>

#if ESP_ARDUINO_VERSION_MAJOR != 3
#error "Use an Arduino-ESP32 3.x board package for this project."
#endif
#if !defined(CONFIG_IDF_TARGET_ESP32) && !defined(CONFIG_IDF_TARGET_ESP32S3)
#error "This firmware profile targets ESP32-WROOM-32 or ESP32-S3."
#endif

// Keep CHANNEL identical to the Pi's nexmon_setup.sh argument and config.yaml.
// Channel 3: quietest channel in the lab scan; 6 and 11 were congested by hotspots and campus APs.
constexpr uint8_t CHANNEL = 3;
constexpr uint32_t PACKETS_PER_SECOND = 100;
constexpr uint32_t PERIOD_US = 1000000UL / PACKETS_PER_SECOND;
const uint8_t BROADCAST_MAC[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};

struct __attribute__((packed)) Probe {
  char signature[8];
  uint32_t sequence;
  uint32_t transmitter_micros;
  uint8_t padding[48];
};
Probe probe = {{'C','S','I','S','T','U','D','1'}, 0, 0, {0}};

portMUX_TYPE counter_mux = portMUX_INITIALIZER_UNLOCKED;
volatile bool in_flight = false;
volatile uint32_t tx_completed = 0;
volatile uint32_t tx_failed = 0;
uint32_t queue_errors = 0;
uint32_t skipped_slots = 0;
uint32_t next_send_us = 0;
uint32_t last_report_ms = 0;

// Espressif changed the send callback's first argument in IDF 5.5.
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
using SendCallbackInfo = esp_now_send_info_t;
#else
using SendCallbackInfo = uint8_t;
#endif
// Explicit declaration keeps Arduino's automatic prototype generation simple.
void on_sent(const SendCallbackInfo *, esp_now_send_status_t status);
void on_sent(const SendCallbackInfo *, esp_now_send_status_t status) {
  portENTER_CRITICAL(&counter_mux);
  if (status == ESP_NOW_SEND_SUCCESS) ++tx_completed;
  else ++tx_failed;
  in_flight = false;
  portEXIT_CRITICAL(&counter_mux);
}

void require_ok(esp_err_t status, const char *operation) {
  if (status == ESP_OK) return;
  Serial.printf("STOP: %s failed: %s (%d)\n", operation, esp_err_to_name(status), status);
  while (true) delay(1000);
}

void setup() {
  Serial.begin(115200);
  delay(1200);  // Do not wait indefinitely for USB; a power bank must work.
  Serial.println("\nCSI Recording Studio transmitter");
  Serial.printf("Arduino %s / ESP-IDF %s\n", ESP_ARDUINO_VERSION_STR, ESP.getSdkVersion());
  if (!WiFi.mode(WIFI_STA)) {
    Serial.println("STOP: cannot start Wi-Fi station interface");
    while (true) delay(1000);
  }
  WiFi.setAutoReconnect(false);
  require_ok(esp_wifi_set_ps(WIFI_PS_NONE), "disable power saving");
  require_ok(esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G | WIFI_PROTOCOL_11N), "set protocols");
  require_ok(esp_wifi_set_bandwidth(WIFI_IF_STA, WIFI_BW_HT20), "set 20 MHz bandwidth");
  require_ok(esp_wifi_set_channel(CHANNEL, WIFI_SECOND_CHAN_NONE), "set fixed channel");
  require_ok(esp_now_init(), "initialize ESP-NOW");
  require_ok(esp_now_register_send_cb(on_sent), "register send callback");

  esp_now_peer_info_t peer = {};
  memcpy(peer.peer_addr, BROADCAST_MAC, sizeof(BROADCAST_MAC));
  peer.channel = CHANNEL;
  peer.ifidx = WIFI_IF_STA;
  peer.encrypt = false;
  require_ok(esp_now_add_peer(&peer), "add broadcast peer");

  // The default 1 Mbps ESP-NOW rate is not OFDM and cannot provide this
  // Nexmon OFDM CSI profile. Force legacy 11g: 64 FFT bins, 52 occupied.
#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 2, 0)
  esp_now_rate_config_t rate = {};
  rate.phymode = WIFI_PHY_MODE_11G;
  rate.rate = WIFI_PHY_RATE_6M;
  rate.ersu = false;
  rate.dcm = false;
  require_ok(esp_now_set_peer_rate_config(BROADCAST_MAC, &rate), "force 6 Mbps OFDM");
#else
  require_ok(esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_6M), "force 6 Mbps OFDM");
#endif

  uint8_t actual_channel = 0;
  wifi_second_chan_t secondary;
  require_ok(esp_wifi_get_channel(&actual_channel, &secondary), "read channel");
  Serial.printf("TRANSMITTER_STA_MAC=%s\n", WiFi.macAddress().c_str());
  Serial.printf("CHANNEL=%u WIDTH=20MHz PHY=11g RATE=6Mbps TARGET=%lu packets/s\n", actual_channel, (unsigned long)PACKETS_PER_SECOND);
  Serial.println("Copy this STA MAC into config.yaml and nexmon_setup.sh --mac.");
  Serial.println("TX success means broadcast sent, not that the Pi received it.");
  next_send_us = micros() + PERIOD_US;
  last_report_ms = millis();
}

void loop() {
  const uint32_t now = micros();
  if (static_cast<int32_t>(now - next_send_us) >= 0) {
    bool busy;
    portENTER_CRITICAL(&counter_mux);
    busy = in_flight;
    if (!busy) in_flight = true;
    portEXIT_CRITICAL(&counter_mux);
    // If the previous frame is still waiting for the channel, retry this slot on
    // the next loop pass (~1 ms) instead of dropping it. A slot is only counted
    // as skipped once a whole period has passed without a chance to send.
    if (!busy) {
      const uint32_t late_slots = (now - next_send_us) / PERIOD_US;
      skipped_slots += late_slots;
      next_send_us += (late_slots + 1) * PERIOD_US;
      probe.transmitter_micros = now;
      ++probe.sequence;
      const esp_err_t status = esp_now_send(BROADCAST_MAC, reinterpret_cast<const uint8_t *>(&probe), sizeof(probe));
      if (status != ESP_OK) {
        ++queue_errors;
        portENTER_CRITICAL(&counter_mux);
        in_flight = false;
        portEXIT_CRITICAL(&counter_mux);
      }
    }
  }
  const uint32_t report_ms = millis();
  if (report_ms - last_report_ms >= 1000) {
    uint32_t completed, failed;
    portENTER_CRITICAL(&counter_mux);
    completed = tx_completed;
    failed = tx_failed;
    tx_completed = 0;
    tx_failed = 0;
    portEXIT_CRITICAL(&counter_mux);
    Serial.printf("interval_ms=%lu sent=%lu failed=%lu queue_errors=%lu skipped=%lu\n",
                  (unsigned long)(report_ms - last_report_ms), (unsigned long)completed,
                  (unsigned long)failed, (unsigned long)queue_errors, (unsigned long)skipped_slots);
    queue_errors = 0;
    skipped_slots = 0;
    last_report_ms = report_ms;
  }
  delay(1);
}
