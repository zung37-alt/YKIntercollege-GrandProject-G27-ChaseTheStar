// g++ test: replays logs/loop_log*.csv through cts_decision.h and checks that the C++ prediction and
// the C++ FLAG_ON decisions equal the Python ones. Build: g++ -O2 -std=c++17 test_harness.cpp -o harness
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
#include "cts_decision.h"
int main(int argc, char** argv) {
  std::ifstream in(argv[1]); float z = atof(argv[2]); int confirm = atoi(argv[3]);
  std::string line; std::getline(in, line);
  std::vector<std::string> head; { std::stringstream s(line); std::string c; while (std::getline(s, c, ',')) head.push_back(c); }
  auto col = [&](const char* n) { for (size_t i = 0; i < head.size(); i++) if (head[i] == n) return (int)i; return -1; };
  std::map<std::string, CtsMonitor> mons; int rows = 0, flagMismatch = 0; double maxDiff = 0; int flags = 0;
  while (std::getline(in, line)) {
    std::vector<std::string> v; std::stringstream s(line); std::string c; while (std::getline(s, c, ',')) v.push_back(c);
    if (v.size() < head.size()) v.resize(head.size());
    CtsFeatures f; std::string st = v[col("station")];
    f.station = st[2] - '0';
    f.dwellMin = atof(v[col("dwell_min")].c_str());
    f.orderK = atoi(v[col("order_k")].c_str()); f.priorN = atoi(v[col("prior_n")].c_str());
    f.priorCorrect = atoi(v[col("prior_correct")].c_str()); f.late = atoi(v[col("late")].c_str());
    f.weekend = atoi(v[col("weekend")].c_str());
    float e = cts_predict(f); double d = fabs(e - atof(v[col("e_model")].c_str())); if (d > maxDiff) maxDiff = d;
    std::string key = v[col("date")] + st;
    if (!mons.count(key)) { CtsMonitor m; m.z = z; m.confirm = confirm; mons[key] = m; }
    bool pyFlag = v[col("model_event")] == "FLAG_ON";
    bool cFlag = false;
    if (atoi(v[col("fail_safe")].c_str()) == 0) cFlag = mons[key].update(atoi(v[col("y_first")].c_str()), e) == CTS_FLAG_ON;
    if (cFlag != pyFlag) flagMismatch++;
    flags += cFlag; rows++;
  }
  printf("rows %d  max|e_cpp - e_py| %.6f  flags %d  flag mismatches %d\n", rows, maxDiff, flags, flagMismatch);
  return flagMismatch == 0 && maxDiff < 1e-3 ? 0 : 1;
}
