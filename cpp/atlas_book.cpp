// Take causal, time-indexed snapshots without materialising the order log.
// A request at t includes every source event with timestamp <= t, in NO order.
#include "olv/normalize.hpp"
#include "olv/order_book.hpp"
#include "olv/orderlog_csv.hpp"

#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using Tick = std::int64_t;
struct Snapshot {
    Tick request, observed, no, bid, bid_qty, ask, ask_qty;
};

int run(const char* path, const std::string& symbol, const std::string& step) {
    std::ifstream input(path);
    if (!input || symbol.empty() || olv::parse_fixed(step).value_or(0) <= 0) {
        throw std::runtime_error("invalid file, symbol or price step");
    }
    input.exceptions(std::ios::badbit);
    std::vector<Tick> times;
    Tick t;
    while (std::cin >> t) {
        if (t < 0 || t >= 86400'000'000'000LL || times.size() >= 1'000'000 ||
            (!times.empty() && t <= times.back())) {
            throw std::runtime_error("expected increasing intraday nanoseconds");
        }
        times.push_back(t);
    }
    if (!std::cin.eof() || times.empty()) throw std::runtime_error("invalid sampling grid");

    olv::OrderBook book;
    std::vector<Snapshot> frames;
    frames.reserve(times.size());
    Tick previous = -1, no = 0;
    const auto emit_before = [&](Tick boundary) {
        while (frames.size() < times.size() && times[frames.size()] < boundary) {
            const auto bid = book.best_bid().value_or(olv::Level{});
            const auto ask = book.best_ask().value_or(olv::Level{});
            frames.push_back({times[frames.size()], previous, no, bid.price_ticks,
                              bid.volume, ask.price_ticks, ask.volume});
        }
    };
    const auto counts = olv::stream_orderlog(
        input, step,
        [&](std::size_t, const olv::Event& e) {
            if (e.seccode != symbol) throw std::runtime_error("expected a single instrument");
            if (e.time_ns < previous) throw std::runtime_error("event clock reversed");
            emit_before(e.time_ns);
            book.apply(e);
            previous = e.time_ns;
            no = e.no;
        },
        [](std::size_t line, std::string_view code, std::string_view) {
            throw std::runtime_error("row " + std::to_string(line) + ": " + std::string(code));
        });
    const auto& s = book.stats();
    if (!counts.parsed || counts.rejected || s.quarantined || s.rejected) {
        throw std::runtime_error("invalid source or unresolved book event");
    }
    emit_before(86400'000'000'000LL);
    std::cout << "at_ns,observed_ns,no,bid,bid_qty,ask,ask_qty\n";
    for (const auto& f : frames) {
        std::cout << f.request << ',' << f.observed << ',' << f.no << ',' << f.bid << ','
                  << f.bid_qty << ',' << f.ask << ',' << f.ask_qty << '\n';
    }
    if (!std::cout.flush()) throw std::runtime_error("output failed");
    std::cerr << "{\"events\":" << s.events << ",\"repairs\":" << s.repaired
              << ",\"crossed_after_event\":" << s.crossed << "}\n";
    return 0;
}
}  // namespace

int main(int argc, char** argv) {
    if (argc != 4) {
        std::cerr << "usage: atlas_book orderlog.csv SYMBOL PRICE_STEP < times_ns.txt\n";
        return 2;
    }
    try {
        return run(argv[1], argv[2], argv[3]);
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
