#include <Arduino.h>
#include <ArduinoJson.h>

#include <atomic>
#include <cstring>

#include "allocator_logic.h"

#ifndef TRANSPORT_WIFI_HTTP
#define TRANSPORT_WIFI_HTTP 1
#endif

#ifndef TRANSPORT_BLE_UART
#define TRANSPORT_BLE_UART 1
#endif

#ifndef WIFI_STA_SSID
#define WIFI_STA_SSID ""
#endif

#ifndef WIFI_STA_PASS
#define WIFI_STA_PASS ""
#endif

#if TRANSPORT_WIFI_HTTP
#include <WebServer.h>
#include <WiFi.h>
#endif

#if TRANSPORT_BLE_UART
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#endif

using elevator_hil::CompactBuilding;
using elevator_hil::CompactElevator;
using elevator_hil::CompactRequest;
using elevator_hil::kMaxElevators;
using elevator_hil::kMaxStops;
using elevator_hil::select_best_elevator;

namespace {

constexpr int kStatusLedPin = 2;
constexpr unsigned long kLedPulseMs = 20;
constexpr size_t kMaxBleRxBytes = 4096;
constexpr size_t kBleTxChunkBytes = 180;
constexpr const char* kNusServiceUuid = "6e400001-b5a3-f393-e0a9-e50e24dcca9e";
constexpr const char* kNusRxCharUuid = "6e400002-b5a3-f393-e0a9-e50e24dcca9e";
constexpr const char* kNusTxCharUuid = "6e400003-b5a3-f393-e0a9-e50e24dcca9e";

uint32_t g_alloc_count = 0;
unsigned long g_led_off_at_ms = 0;
bool g_led_active = false;

void trigger_led_pulse() {
  digitalWrite(kStatusLedPin, HIGH);
  g_led_off_at_ms = millis() + kLedPulseMs;
  g_led_active = true;
}

void update_led_pulse() {
  if (g_led_active && static_cast<long>(millis() - g_led_off_at_ms) >= 0) {
    digitalWrite(kStatusLedPin, LOW);
    g_led_active = false;
  }
}

String process_json_command(const char* raw_json, size_t len) {
  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, raw_json, len);
  if (err) {
    return "{\"error\":\"invalid_json\"}";
  }

  const char* cmd = doc["cmd"] | "";
  if (std::strcmp(cmd, "ping") == 0) {
    JsonDocument health_doc;
    health_doc["status"] = "ok";
    health_doc["algo"] = "esp32_optimal_dd";
    health_doc["heap_free"] = ESP.getFreeHeap();
    health_doc["alloc_count"] = g_alloc_count;
    String out;
    serializeJson(health_doc, out);
    return out;
  }

  JsonObjectConst req_obj = doc["req"].as<JsonObjectConst>();
  JsonObjectConst bldg_obj = doc["bldg"].as<JsonObjectConst>();
  if (req_obj.isNull() || bldg_obj.isNull()) {
    return "{\"error\":\"missing_req_or_bldg\"}";
  }

  const unsigned long t_start_us = micros();
  CompactRequest req;
  req.id = req_obj["id"] | 0;
  req.call_time_s = req_obj["t"] | 0.0f;
  req.src = req_obj["src"] | 0;
  req.target = req_obj["tgt"] | 0;
  req.pax = req_obj["pax"] | 1;
  req.weight_kg = req_obj["wt"] | 75.0f;

  CompactBuilding bldg;
  bldg.current_time_s = bldg_obj["t"] | 0.0f;
  bldg.min_floor = bldg_obj["min_f"] | 0;
  bldg.max_floor = bldg_obj["max_f"] | 14;
  bldg.floor_height_m = bldg_obj["fh"] | 3.5f;

  JsonArrayConst elevs = bldg_obj["elevs"].as<JsonArrayConst>();
  int idx = 0;
  for (JsonObjectConst e : elevs) {
    if (idx >= kMaxElevators) {
      break;
    }
    CompactElevator& dst = bldg.elevators[idx];
    dst.id = e["id"] | idx;
    dst.floor_pos = e["fl"] | 0.0f;
    dst.dir = static_cast<int8_t>(e["dir"] | 0);
    dst.velocity_mps = e["vel"] | 0.0f;
    dst.pax = e["pax"] | 0;
    dst.cap_pax = e["cap"] | 10;
    dst.weight_kg = e["wt"] | 0.0f;
    dst.cap_kg = e["cap_w"] | 800.0f;
    dst.max_wait_s = e["max_w"] | 0.0f;
    dst.doors_closing = std::strcmp(e["st"] | "", "DOORS_CLOSING") == 0;
    dst.stop_count = 0;
    JsonArrayConst stops = e["stops"].as<JsonArrayConst>();
    for (JsonVariantConst s : stops) {
      if (dst.stop_count >= kMaxStops) {
        break;
      }
      dst.stops[dst.stop_count++] = s.as<int32_t>();
    }
    ++idx;
  }
  bldg.elevator_count = idx;

  const int32_t chosen_id = select_best_elevator(req, bldg);
  const unsigned long elapsed_us = micros() - t_start_us;
  ++g_alloc_count;
  trigger_led_pulse();

  JsonDocument resp_doc;
  resp_doc["req_id"] = req.id;
  resp_doc["elevator_id"] = chosen_id;
  resp_doc["stop_queue_override"] = nullptr;
  resp_doc["algo"] = "esp32_optimal_dd";
  resp_doc["device_us"] = elapsed_us;
  resp_doc["heap_free"] = ESP.getFreeHeap();

  String out;
  serializeJson(resp_doc, out);
  Serial.printf("[ESP32] req=%d (%d->%d) -> E%d in %lu us\n",
                req.id, req.src, req.target, chosen_id, elapsed_us);
  return out;
}

#if TRANSPORT_WIFI_HTTP
WebServer g_http_server(80);

void setup_wifi_http() {
  if (std::strlen(WIFI_STA_SSID) > 0) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_STA_SSID, WIFI_STA_PASS);
    const unsigned long deadline = millis() + 8000;
    while (WiFi.status() != WL_CONNECTED && millis() < deadline) {
      delay(200);
    }
  }
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.mode(WIFI_AP);
    WiFi.softAP("ElevatorESP32-Setup", "elevator123");
    Serial.print("[WiFi AP] IP: ");
    Serial.println(WiFi.softAPIP());
  } else {
    Serial.print("[WiFi STA] IP: ");
    Serial.println(WiFi.localIP());
  }

  g_http_server.on("/health", HTTP_GET, []() {
    String body = process_json_command("{\"cmd\":\"ping\"}", 14);
    g_http_server.sendHeader("Connection", "close");
    g_http_server.send(200, "application/json", body);
  });

  g_http_server.on("/allocate", HTTP_POST, []() {
    String body = g_http_server.arg("plain");
    String reply = process_json_command(body.c_str(), body.length());
    const int status = reply.indexOf("\"error\"") >= 0 ? 400 : 200;
    g_http_server.sendHeader("Connection", "close");
    g_http_server.send(status, "application/json", reply);
  });

  g_http_server.begin();
}
#endif

#if TRANSPORT_BLE_UART
BLECharacteristic* g_tx_char = nullptr;
std::atomic<bool> g_ble_client_connected{false};
char g_ble_rx_buf[kMaxBleRxBytes] = {};
size_t g_ble_rx_len = 0;
portMUX_TYPE g_ble_mux = portMUX_INITIALIZER_UNLOCKED;

void send_ble_ndjson(const String& json_line) {
  if (!g_ble_client_connected.load() || g_tx_char == nullptr) {
    return;
  }
  String framed = json_line + "\n";
  const size_t total = framed.length();
  for (size_t offset = 0; offset < total; offset += kBleTxChunkBytes) {
    const size_t n = (offset + kBleTxChunkBytes <= total) ? kBleTxChunkBytes : (total - offset);
    g_tx_char->setValue(reinterpret_cast<const uint8_t*>(framed.c_str() + offset), n);
    g_tx_char->notify();
    delay(2);
  }
}

class NusServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer* /*server*/) override {
    portENTER_CRITICAL(&g_ble_mux);
    g_ble_rx_len = 0;
    portEXIT_CRITICAL(&g_ble_mux);
    g_ble_client_connected.store(true);
    Serial.println("[BLE] Client connected");
  }
  void onDisconnect(BLEServer* server) override {
    g_ble_client_connected.store(false);
    portENTER_CRITICAL(&g_ble_mux);
    g_ble_rx_len = 0;
    portEXIT_CRITICAL(&g_ble_mux);
    Serial.println("[BLE] Client disconnected; re-advertising");
    server->startAdvertising();
  }
};

class NusRxCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* characteristic) override {
    std::string chunk = characteristic->getValue();
    if (chunk.empty()) {
      return;
    }
    const size_t n = chunk.size();
    portENTER_CRITICAL(&g_ble_mux);
    if (n >= kMaxBleRxBytes) {
      g_ble_rx_len = 0;
    } else {
      if (g_ble_rx_len + n > kMaxBleRxBytes) {
        g_ble_rx_len = 0;
      }
      std::memcpy(g_ble_rx_buf + g_ble_rx_len, chunk.data(), n);
      g_ble_rx_len += n;
    }
    portEXIT_CRITICAL(&g_ble_mux);
  }
};

void setup_ble_uart() {
  BLEDevice::init("ElevatorESP32");
  BLEServer* server = BLEDevice::createServer();
  server->setCallbacks(new NusServerCallbacks());
  BLEService* service = server->createService(kNusServiceUuid);

  g_tx_char = service->createCharacteristic(
      kNusTxCharUuid, BLECharacteristic::PROPERTY_NOTIFY);
  g_tx_char->addDescriptor(new BLE2902());

  BLECharacteristic* rx_char = service->createCharacteristic(
      kNusRxCharUuid, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  rx_char->setCallbacks(new NusRxCallbacks());

  service->start();
  BLEAdvertising* adv = BLEDevice::getAdvertising();
  adv->addServiceUUID(kNusServiceUuid);
  adv->setScanResponse(true);
  BLEDevice::startAdvertising();
  Serial.println("[BLE] Advertising NUS as ElevatorESP32");
}

void poll_ble_rx() {
  char local_line[kMaxBleRxBytes] = {};
  size_t line_len = 0;
  bool has_line = false;

  portENTER_CRITICAL(&g_ble_mux);
  void* nl_ptr = std::memchr(g_ble_rx_buf, '\n', g_ble_rx_len);
  if (nl_ptr != nullptr) {
    const size_t nl_idx = static_cast<const char*>(nl_ptr) - g_ble_rx_buf;
    line_len = nl_idx;
    if (line_len > 0) {
      std::memcpy(local_line, g_ble_rx_buf, line_len);
    }
    const size_t rem = g_ble_rx_len - (nl_idx + 1);
    if (rem > 0) {
      std::memmove(g_ble_rx_buf, g_ble_rx_buf + nl_idx + 1, rem);
    }
    g_ble_rx_len = rem;
    has_line = true;
  }
  portEXIT_CRITICAL(&g_ble_mux);

  if (has_line) {
    while (line_len > 0 && (local_line[line_len - 1] == '\r' || local_line[line_len - 1] == ' ')) {
      --line_len;
    }
    if (line_len > 0) {
      String reply = process_json_command(local_line, line_len);
      send_ble_ndjson(reply);
    }
  }
}
#endif

}  // namespace

void setup() {
  pinMode(kStatusLedPin, OUTPUT);
  digitalWrite(kStatusLedPin, LOW);
  Serial.begin(115200);
  delay(200);
  Serial.println("[ESP32] Smart Elevator DD HIL Node starting...");

#if TRANSPORT_WIFI_HTTP
  setup_wifi_http();
#endif
#if TRANSPORT_BLE_UART
  setup_ble_uart();
#endif
}

void loop() {
  update_led_pulse();
#if TRANSPORT_WIFI_HTTP
  g_http_server.handleClient();
#endif
#if TRANSPORT_BLE_UART
  poll_ble_rx();
#endif
  delay(1);
}
