// Host-side tests for heartbeat_json.h (the warden report body). Build and run:
//   g++ -std=c++17 -Wall -Wextra -Werror -I.. test_heartbeat_json.cpp -o /tmp/hb_test && /tmp/hb_test
#include <cstdio>
#include <string>
#include <vector>
#include "heartbeat_json.h"

static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); fails++; } } while (0)

static bool has(const std::string &s, const std::string &sub) { return s.find(sub) != std::string::npos; }

int main(int argc, char **argv) {
  using namespace wd;
  if (argc > 1 && std::string(argv[1]) == "--print") {   // sample body, parsed as JSON by tests/check_config.py
    std::vector<HbTarget> s = {{"Router (:80)", "192.0.2.1", 80, "up", 0}, {"Q\"uote\\", "192.0.2.2", 1, "down", 3}};
    std::printf("%s\n", heartbeat_json("homelab-watchdog", 1, 2, 3, s).c_str());
    return 0;
  }
  // escaping
  CHECK(json_escape("plain") == "plain");
  CHECK(json_escape("a\"b") == "a\\\"b");
  CHECK(json_escape("a\\b") == "a\\\\b");
  CHECK(json_escape("l1\nl2\t") == "l1\\nl2\\t");
  CHECK(json_escape(std::string("\x01", 1)) == "\\u0001");
  CHECK(json_escape("caf\xc3\xa9") == "caf\xc3\xa9");   // UTF-8 passes through

  // body
  std::vector<HbTarget> ts = {
    {"Router (:80)", "192.0.2.1", 80, "up", 0},
    {"Node \"1\"", "192.0.2.20", 8006, "down", 4},
    {"DNS blocker (:3053)", "192.0.2.1", 3053, "failing", 1},
    {"Internet", "1.1.1.1", 443, "waiting", 0},
  };
  std::string j = heartbeat_json("homelab-watchdog", 3600, 42, 2, ts);
  CHECK(j.front() == '{' && j.back() == '}');
  CHECK(has(j, "\"schema\":\"homelab-watchdog/heartbeat-v1\""));
  CHECK(has(j, "\"source\":\"homelab-watchdog\""));
  CHECK(has(j, "\"kind\":\"watcher\""));
  CHECK(has(j, "\"uptime_s\":3600"));
  CHECK(has(j, "\"cycle\":42"));
  CHECK(has(j, "\"queued_alerts\":2"));
  CHECK(has(j, "\"targets_total\":4"));
  CHECK(has(j, "\"targets_down\":1"));            // only "down" counts, not "failing"
  CHECK(has(j, "\"note\":\"3 of 4 targets up\""));
  CHECK(has(j, "{\"name\":\"Node \\\"1\\\"\",\"host\":\"192.0.2.20\",\"port\":8006,\"state\":\"down\",\"fails\":4}"));
  CHECK(!has(j, "token"));                        // the token goes in a header, never the body
  CHECK(!has(j, "wake"));

  // empty target list is still valid JSON
  std::string e = heartbeat_json("x", 0, 0, 0, {});
  CHECK(has(e, "\"targets\":[]}"));
  CHECK(has(e, "\"note\":\"0 of 0 targets up\""));

  // https only
  CHECK(heartbeat_url_ok("https://warden.example.net/api/v1/heartbeat/push"));
  CHECK(!heartbeat_url_ok("http://warden.example.net/api/v1/heartbeat/push"));
  CHECK(!heartbeat_url_ok("https://"));
  CHECK(!heartbeat_url_ok(""));
  CHECK(!heartbeat_url_ok("HTTPS://warden.example.net/"));   // keep it simple: lower-case scheme only

  if (fails) { std::printf("%d check(s) failed\n", fails); return 1; }
  std::printf("heartbeat_json: all checks passed\n");
  return 0;
}
