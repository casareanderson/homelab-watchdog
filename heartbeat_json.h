// heartbeat_json.h: builds the status JSON that the watchdog posts to warden's heartbeat each cycle.
// Plain C++17 with no ESP-IDF headers, so tests/test_heartbeat_json.cpp can compile and check it on a PC.
#pragma once
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace wd {

// One target's state as the watchdog sees it this cycle.
struct HbTarget {
  std::string name;
  std::string host;
  uint16_t port;
  std::string state;   // "up", "failing", "down" or "waiting"
  int fails;
};

// JSON string escaping (quotes, backslash, control characters). UTF-8 bytes pass through unchanged.
inline std::string json_escape(const std::string &s) {
  std::string o;
  o.reserve(s.size() + 8);
  for (unsigned char c : s) {
    switch (c) {
      case '"': o += "\\\""; break;
      case '\\': o += "\\\\"; break;
      case '\n': o += "\\n"; break;
      case '\r': o += "\\r"; break;
      case '\t': o += "\\t"; break;
      default:
        if (c < 0x20) {
          char b[8];
          std::snprintf(b, sizeof(b), "\\u%04x", c);
          o += b;
        } else {
          o += (char) c;
        }
    }
  }
  return o;
}

// The report. Field names follow warden's `hb` table where one exists (state, uptime_s, note).
// "schema" lets warden reject a body it does not understand.
inline std::string heartbeat_json(const std::string &source, uint64_t uptime_s, uint32_t cycle, int queued,
                                  const std::vector<HbTarget> &targets) {
  int down = 0;
  for (const auto &t : targets)
    if (t.state == "down") down++;
  const int total = (int) targets.size();
  std::string o = "{\"schema\":\"homelab-watchdog/heartbeat-v1\",\"source\":\"" + json_escape(source) + "\"";
  o += ",\"kind\":\"watcher\",\"state\":\"up\"";
  o += ",\"uptime_s\":" + std::to_string(uptime_s);
  o += ",\"cycle\":" + std::to_string(cycle);
  o += ",\"queued_alerts\":" + std::to_string(queued);
  o += ",\"targets_total\":" + std::to_string(total);
  o += ",\"targets_down\":" + std::to_string(down);
  o += ",\"note\":\"" + std::to_string(total - down) + " of " + std::to_string(total) + " targets up\"";
  o += ",\"targets\":[";
  for (size_t i = 0; i < targets.size(); i++) {
    const auto &t = targets[i];
    if (i) o += ",";
    o += "{\"name\":\"" + json_escape(t.name) + "\",\"host\":\"" + json_escape(t.host) + "\",\"port\":" +
         std::to_string(t.port) + ",\"state\":\"" + json_escape(t.state) + "\",\"fails\":" + std::to_string(t.fails) +
         "}";
  }
  o += "]}";
  return o;
}

// Only send the bearer token over TLS. A plain-http URL is refused (the token would cross the LAN in clear).
inline bool heartbeat_url_ok(const std::string &url) { return url.rfind("https://", 0) == 0 && url.size() > 8; }

}  // namespace wd
