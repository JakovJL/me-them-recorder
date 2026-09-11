#include <transcribe.h>
#include <transcribe/parakeet.h>

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <deque>
#include <filesystem>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

namespace {

constexpr std::size_t kMaxLineBytes = 1024 * 1024;
constexpr int kProtocolVersion = 1;
constexpr std::size_t kStableHypothesisCount = 3;
// 4 hours of 16 kHz mono float PCM is the offline buffer ceiling.
constexpr std::size_t kMaxOfflineSamples = 16000ULL * 60ULL * 60ULL * 4ULL;

struct StreamView {
    std::deque<std::string> full_history;
    std::string committed;
};

struct Json {
    enum class Kind { Null, Bool, Number, String, Object } kind = Kind::Null;
    bool boolean = false;
    std::int64_t number = 0;
    std::string string;
    std::map<std::string, Json> object;

    const Json & at(const std::string & key) const {
        static const Json missing;
        const auto found = object.find(key);
        return found == object.end() ? missing : found->second;
    }
};

void append_utf8(std::string & out, std::uint32_t cp) {
    if (cp <= 0x7f) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7ff) {
        out.push_back(static_cast<char>(0xc0 | (cp >> 6)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    } else if (cp <= 0xffff) {
        out.push_back(static_cast<char>(0xe0 | (cp >> 12)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    } else {
        out.push_back(static_cast<char>(0xf0 | (cp >> 18)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3f)));
        out.push_back(static_cast<char>(0x80 | (cp & 0x3f)));
    }
}

class Parser {
public:
    explicit Parser(const std::string & input) : input_(input) {}

    Json parse() {
        Json value = parse_value();
        whitespace();
        if (position_ != input_.size()) {
            fail("trailing JSON data");
        }
        return value;
    }

private:
    const std::string & input_;
    std::size_t position_ = 0;

    [[noreturn]] void fail(const char * message) const {
        throw std::runtime_error(message);
    }

    void whitespace() {
        while (position_ < input_.size() &&
               std::isspace(static_cast<unsigned char>(input_[position_]))) {
            ++position_;
        }
    }

    char take() {
        if (position_ >= input_.size()) fail("unexpected end of JSON");
        return input_[position_++];
    }

    Json parse_value() {
        whitespace();
        if (position_ >= input_.size()) fail("missing JSON value");
        const char current = input_[position_];
        if (current == '{') return parse_object();
        if (current == '"') {
            Json value;
            value.kind = Json::Kind::String;
            value.string = parse_string();
            return value;
        }
        if (current == '-' || std::isdigit(static_cast<unsigned char>(current))) {
            return parse_number();
        }
        if (input_.compare(position_, 4, "true") == 0) {
            position_ += 4;
            Json value;
            value.kind = Json::Kind::Bool;
            value.boolean = true;
            return value;
        }
        if (input_.compare(position_, 5, "false") == 0) {
            position_ += 5;
            Json value;
            value.kind = Json::Kind::Bool;
            return value;
        }
        if (input_.compare(position_, 4, "null") == 0) {
            position_ += 4;
            return {};
        }
        fail("unsupported JSON value");
    }

    Json parse_object() {
        Json value;
        value.kind = Json::Kind::Object;
        if (take() != '{') fail("expected object");
        whitespace();
        if (position_ < input_.size() && input_[position_] == '}') {
            ++position_;
            return value;
        }
        while (true) {
            whitespace();
            if (position_ >= input_.size() || input_[position_] != '"') {
                fail("expected object key");
            }
            const std::string key = parse_string();
            whitespace();
            if (take() != ':') fail("expected colon");
            value.object.emplace(key, parse_value());
            whitespace();
            const char separator = take();
            if (separator == '}') break;
            if (separator != ',') fail("expected comma");
        }
        return value;
    }

    std::uint32_t hex4() {
        std::uint32_t value = 0;
        for (int index = 0; index < 4; ++index) {
            const char ch = take();
            value <<= 4;
            if (ch >= '0' && ch <= '9') value |= static_cast<unsigned>(ch - '0');
            else if (ch >= 'a' && ch <= 'f') value |= static_cast<unsigned>(ch - 'a' + 10);
            else if (ch >= 'A' && ch <= 'F') value |= static_cast<unsigned>(ch - 'A' + 10);
            else fail("invalid unicode escape");
        }
        return value;
    }

    std::string parse_string() {
        if (take() != '"') fail("expected string");
        std::string value;
        while (true) {
            const char ch = take();
            if (ch == '"') return value;
            if (static_cast<unsigned char>(ch) < 0x20) fail("control in string");
            if (ch != '\\') {
                value.push_back(ch);
                continue;
            }
            switch (take()) {
                case '"': value.push_back('"'); break;
                case '\\': value.push_back('\\'); break;
                case '/': value.push_back('/'); break;
                case 'b': value.push_back('\b'); break;
                case 'f': value.push_back('\f'); break;
                case 'n': value.push_back('\n'); break;
                case 'r': value.push_back('\r'); break;
                case 't': value.push_back('\t'); break;
                case 'u': {
                    std::uint32_t cp = hex4();
                    if (cp >= 0xd800 && cp <= 0xdbff) {
                        if (take() != '\\' || take() != 'u') fail("invalid surrogate");
                        const std::uint32_t low = hex4();
                        if (low < 0xdc00 || low > 0xdfff) fail("invalid surrogate");
                        cp = 0x10000 + ((cp - 0xd800) << 10) + (low - 0xdc00);
                    }
                    append_utf8(value, cp);
                    break;
                }
                default: fail("invalid string escape");
            }
        }
    }

    Json parse_number() {
        const std::size_t begin = position_;
        if (input_[position_] == '-') ++position_;
        if (position_ >= input_.size() ||
            !std::isdigit(static_cast<unsigned char>(input_[position_]))) {
            fail("invalid number");
        }
        while (position_ < input_.size() &&
               std::isdigit(static_cast<unsigned char>(input_[position_]))) {
            ++position_;
        }
        Json value;
        value.kind = Json::Kind::Number;
        try {
            value.number = std::stoll(input_.substr(begin, position_ - begin));
        } catch (...) {
            fail("number out of range");
        }
        return value;
    }
};

std::string json_escape(const std::string & value) {
    std::ostringstream out;
    out << '"';
    static const char * hex = "0123456789abcdef";
    for (const unsigned char ch : value) {
        switch (ch) {
            case '"': out << "\\\""; break;
            case '\\': out << "\\\\"; break;
            case '\b': out << "\\b"; break;
            case '\f': out << "\\f"; break;
            case '\n': out << "\\n"; break;
            case '\r': out << "\\r"; break;
            case '\t': out << "\\t"; break;
            default:
                if (ch < 0x20) {
                    out << "\\u00" << hex[ch >> 4] << hex[ch & 15];
                } else {
                    out << static_cast<char>(ch);
                }
        }
    }
    out << '"';
    return out.str();
}

std::size_t utf8_floor_boundary(const std::string & value, std::size_t position) {
    position = std::min(position, value.size());
    if (position >= value.size()) return value.size();
    while (position > 0 &&
           (static_cast<unsigned char>(value[position]) & 0xc0u) == 0x80u) {
        --position;
    }
    return position;
}

std::size_t common_prefix_bytes(const std::deque<std::string> & history) {
    if (history.empty()) return 0;
    std::size_t prefix = history.front().size();
    for (const std::string & candidate : history) {
        prefix = std::min(prefix, candidate.size());
        std::size_t index = 0;
        while (index < prefix && history.front()[index] == candidate[index]) {
            ++index;
        }
        prefix = index;
    }
    return utf8_floor_boundary(history.back(), prefix);
}

std::size_t complete_word_boundary(const std::string & value, std::size_t position) {
    position = utf8_floor_boundary(value, position);
    while (position > 0 &&
           !std::isspace(static_cast<unsigned char>(value[position - 1]))) {
        --position;
    }
    return position;
}

std::vector<std::uint8_t> decode_base64(const std::string & value) {
    static const std::string alphabet =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::vector<std::uint8_t> output;
    std::uint32_t accumulator = 0;
    int sextets = 0;
    for (const unsigned char ch : value) {
        if (ch == '=') break;
        const auto offset = alphabet.find(static_cast<char>(ch));
        if (offset == std::string::npos) throw std::runtime_error("invalid base64");
        accumulator = (accumulator << 6) | static_cast<std::uint32_t>(offset);
        ++sextets;
        if (sextets == 4) {
            output.push_back(static_cast<std::uint8_t>((accumulator >> 16) & 0xff));
            output.push_back(static_cast<std::uint8_t>((accumulator >> 8) & 0xff));
            output.push_back(static_cast<std::uint8_t>(accumulator & 0xff));
            accumulator = 0;
            sextets = 0;
        }
    }
    if (sextets == 2) {
        output.push_back(static_cast<std::uint8_t>((accumulator >> 4) & 0xff));
    } else if (sextets == 3) {
        output.push_back(static_cast<std::uint8_t>((accumulator >> 10) & 0xff));
        output.push_back(static_cast<std::uint8_t>((accumulator >> 2) & 0xff));
    } else if (sextets != 0) {
        throw std::runtime_error("invalid base64 length");
    }
    return output;
}

transcribe_backend_request backend_from(const std::string & value) {
    if (value.empty() || value == "auto") return TRANSCRIBE_BACKEND_AUTO;
    if (value == "cpu") return TRANSCRIBE_BACKEND_CPU;
    if (value == "vulkan") return TRANSCRIBE_BACKEND_VULKAN;
    throw std::runtime_error("unsupported backend");
}

struct ModelDeleter {
    void operator()(transcribe_model * model) const { transcribe_model_free(model); }
};
struct SessionDeleter {
    void operator()(transcribe_session * session) const { transcribe_session_free(session); }
};

using ModelPtr = std::unique_ptr<transcribe_model, ModelDeleter>;
using SessionPtr = std::unique_ptr<transcribe_session, SessionDeleter>;

class Runtime {
public:
    explicit Runtime(fs::path model_root)
        : model_root_(fs::weakly_canonical(std::move(model_root))) {}

    std::string dispatch(const Json & request) {
        if (request.kind != Json::Kind::Object) throw std::runtime_error("request must be object");
        const Json & method_json = request.at("method");
        if (method_json.kind != Json::Kind::String) throw std::runtime_error("method is required");
        const Json & params = request.at("params");
        const std::string & method = method_json.string;
        if (method == "hello") {
            const std::string vulkan = transcribe_backend_available(TRANSCRIBE_BACKEND_VULKAN)
                ? ",\"vulkan\"" : "";
            return "{\"protocol_version\":1,\"runtime\":\"MeThemLiveRuntime\",\"transcribe_version\":" +
                   json_escape(transcribe_version()) +
                   ",\"transcribe_commit\":" + json_escape(transcribe_version_commit()) +
                   ",\"capabilities\":[\"streaming\",\"multi-session\"," +
                   json_escape("offline") + ",\"cpu\"" + vulkan + "]}";
        }
        if (method == "load_model") return load_model(params);
        if (method == "unload_model") {
            unload();
            return "{}";
        }
        if (method == "begin") return begin(params);
        if (method == "feed") return feed(params, false);
        if (method == "finalize") return feed(params, true);
        if (method == "offline_begin") return offline_begin(params);
        if (method == "offline_feed") return offline_feed(params);
        if (method == "offline_run") return offline_run(params);
        if (method == "shutdown") {
            shutdown_ = true;
            unload();
            return "{}";
        }
        throw std::runtime_error("unknown method");
    }

    bool shutdown_requested() const { return shutdown_; }

private:
    fs::path model_root_;
    ModelPtr model_;
    std::map<std::string, SessionPtr> sessions_;
    std::map<std::string, StreamView> stream_views_;
    std::vector<float> offline_samples_;
    std::string offline_language_;
    bool offline_active_ = false;
    bool shutdown_ = false;

    static const std::string & string_param(const Json & params, const char * key) {
        const Json & value = params.at(key);
        if (value.kind != Json::Kind::String) throw std::runtime_error(std::string(key) + " is required");
        return value.string;
    }

    void unload() {
        sessions_.clear();
        stream_views_.clear();
        offline_samples_.clear();
        offline_language_.clear();
        offline_active_ = false;
        model_.reset();
    }

    bool inside_root(const fs::path & candidate) const {
        auto root = model_root_.begin();
        auto part = candidate.begin();
        for (; root != model_root_.end(); ++root, ++part) {
            if (part == candidate.end() || *root != *part) return false;
        }
        return true;
    }

    std::string load_model(const Json & params) {
        unload();
        const fs::path path = fs::weakly_canonical(fs::u8path(string_param(params, "path")));
        if (!inside_root(path) || !fs::is_regular_file(path)) {
            throw std::runtime_error("model path is outside model root or missing");
        }
        transcribe_model_load_params load_params;
        transcribe_model_load_params_init(&load_params);
        load_params.backend = backend_from(string_param(params, "backend"));
        transcribe_model * raw = nullptr;
        const std::string utf8_path = path.u8string();
        const transcribe_status status = transcribe_model_load_file(
            utf8_path.c_str(), &load_params, &raw
        );
        if (status != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("model load failed: ") + transcribe_status_string(status));
        }
        model_.reset(raw);
        return "{\"backend\":" + json_escape(transcribe_model_backend(model_.get())) +
               ",\"architecture\":" + json_escape(transcribe_model_arch_string(model_.get())) + "}";
    }

    std::string begin(const Json & params) {
        if (!model_) throw std::runtime_error("model is not loaded");
        const std::string stream = string_param(params, "stream");
        if (stream != "me" && stream != "them") throw std::runtime_error("invalid stream");
        const std::string language = string_param(params, "language");
        transcribe_session * raw = nullptr;
        const transcribe_status init = transcribe_session_init(model_.get(), nullptr, &raw);
        if (init != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("session init failed: ") + transcribe_status_string(init));
        }
        SessionPtr session(raw);
        transcribe_run_params run_params;
        transcribe_run_params_init(&run_params);
        run_params.language = language == "auto" ? nullptr : language.c_str();
        transcribe_stream_params stream_params;
        transcribe_stream_params_init(&stream_params);
        stream_params.commit_policy = TRANSCRIBE_STREAM_COMMIT_STABLE_PREFIX;
        // Keep the generic policy eager for model families that honor it. The
        // Parakeet/Nemotron extension below has its own native commit
        // boundaries and may ignore this generic field.
        stream_params.stable_prefix_agreement_n = 1;
        transcribe_parakeet_stream_ext parakeet_stream;
        transcribe_parakeet_stream_ext_init(&parakeet_stream);
        if (transcribe_model_accepts_ext_kind(
                model_.get(), TRANSCRIBE_EXT_SLOT_STREAM,
                TRANSCRIBE_EXT_KIND_PARAKEET_STREAM)) {
            // Nemotron 3.5 was trained for R={0,3,6,13}. Live streams pin
            // R=0 so commit boundaries reach the drawer promptly; an
            // offline full-file decode may pass a larger trained value for
            // accuracy through the optional context_right parameter.
            const Json & context = params.at("context_right");
            int att_context_right = 0;
            if (context.kind == Json::Kind::Number) {
                att_context_right = static_cast<int>(context.number);
                if (!(att_context_right == 0 || att_context_right == 3
                        || att_context_right == 6 || att_context_right == 13)) {
                    throw std::runtime_error("invalid context_right");
                }
            }
            parakeet_stream.att_context_right = att_context_right;
            stream_params.family = &parakeet_stream.ext;
        }
        const transcribe_status started = transcribe_stream_begin(
            session.get(), &run_params, &stream_params
        );
        if (started != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("stream begin failed: ") + transcribe_status_string(started));
        }
        sessions_[stream] = std::move(session);
        stream_views_[stream] = {};
        return "{}";
    }

    std::string snapshot(
        const std::string & stream,
        transcribe_session * session,
        std::int64_t input_ms,
        bool finalized
    ) {
        transcribe_stream_text text;
        transcribe_stream_text_init(&text);
        const transcribe_status status = transcribe_stream_get_text(session, &text);
        if (status != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("stream text failed: ") + transcribe_status_string(status));
        }
        const std::string full(
            text.full_text ? text.full_text : "",
            static_cast<std::size_t>(text.full_text_bytes)
        );
        StreamView & view = stream_views_[stream];
        view.full_history.push_back(full);
        while (view.full_history.size() > kStableHypothesisCount) {
            view.full_history.pop_front();
        }
        if (finalized) {
            view.committed = full;
        } else if (view.full_history.size() == kStableHypothesisCount) {
            const std::size_t candidate = complete_word_boundary(
                full,
                common_prefix_bytes(view.full_history)
            );
            if (candidate > view.committed.size() &&
                full.compare(0, view.committed.size(), view.committed) == 0) {
                view.committed = full.substr(0, candidate);
            }
        }
        const std::string tentative = full.size() >= view.committed.size() &&
                full.compare(0, view.committed.size(), view.committed) == 0
            ? full.substr(view.committed.size())
            : full;
        const std::string & committed = view.committed;
        return "{\"committed\":" + json_escape(committed) +
               ",\"unstable\":" + json_escape(tentative) +
               ",\"input_ms\":" + std::to_string(input_ms) + "}";
    }

    std::string feed(const Json & params, bool final) {
        const std::string stream = string_param(params, "stream");
        const auto found = sessions_.find(stream);
        if (found == sessions_.end()) throw std::runtime_error("stream is not active");
        transcribe_stream_update update;
        transcribe_stream_update_init(&update);
        transcribe_status status = TRANSCRIBE_OK;
        if (final) {
            status = transcribe_stream_finalize(found->second.get(), &update);
        } else {
            const std::vector<std::uint8_t> bytes = decode_base64(string_param(params, "pcm16"));
            if (bytes.empty() || bytes.size() % 2 != 0) throw std::runtime_error("invalid pcm16 payload");
            std::vector<float> samples(bytes.size() / 2);
            for (std::size_t index = 0; index < samples.size(); ++index) {
                const std::uint16_t packed = static_cast<std::uint16_t>(bytes[index * 2]) |
                    (static_cast<std::uint16_t>(bytes[index * 2 + 1]) << 8);
                const std::int32_t pcm = packed >= 0x8000u
                    ? static_cast<std::int32_t>(packed) - 0x10000
                    : static_cast<std::int32_t>(packed);
                samples[index] = static_cast<float>(pcm) / 32768.0f;
            }
            status = transcribe_stream_feed(
                found->second.get(), samples.data(), static_cast<int>(samples.size()), &update
            );
        }
        if (status != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("stream operation failed: ") + transcribe_status_string(status));
        }
        return snapshot(stream, found->second.get(), update.input_received_ms, final);
    }

    std::string offline_begin(const Json & params) {
        if (!model_) throw std::runtime_error("model is not loaded");
        const Json & language = params.at("language");
        if (language.kind != Json::Kind::Null && language.kind != Json::Kind::String) {
            throw std::runtime_error("language must be a string");
        }
        offline_language_ = language.kind == Json::Kind::String ? language.string : "";
        offline_samples_.clear();
        offline_active_ = true;
        return "{}";
    }

    std::string offline_feed(const Json & params) {
        if (!offline_active_) throw std::runtime_error("offline session is not active");
        const std::vector<std::uint8_t> bytes = decode_base64(string_param(params, "pcm16"));
        if (bytes.empty() || bytes.size() % 2 != 0) throw std::runtime_error("invalid pcm16 payload");
        const std::size_t incoming = bytes.size() / 2;
        if (offline_samples_.size() + incoming > kMaxOfflineSamples) {
            throw std::runtime_error("offline buffer limit exceeded");
        }
        for (std::size_t index = 0; index < incoming; ++index) {
            const std::uint16_t packed = static_cast<std::uint16_t>(bytes[index * 2]) |
                (static_cast<std::uint16_t>(bytes[index * 2 + 1]) << 8);
            const std::int32_t pcm = packed >= 0x8000u
                ? static_cast<std::int32_t>(packed) - 0x10000
                : static_cast<std::int32_t>(packed);
            offline_samples_.push_back(static_cast<float>(pcm) / 32768.0f);
        }
        return "{\"buffered_ms\":" + std::to_string(
            static_cast<std::int64_t>(offline_samples_.size()) * 1000 / 16000) + "}";
    }

    std::string offline_run(const Json &) {
        if (!offline_active_) throw std::runtime_error("offline session is not active");
        if (offline_samples_.empty()) throw std::runtime_error("no audio was fed");
        transcribe_session * raw = nullptr;
        const transcribe_status init = transcribe_session_init(model_.get(), nullptr, &raw);
        if (init != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("session init failed: ") + transcribe_status_string(init));
        }
        SessionPtr session(raw);
        transcribe_run_params run_params;
        transcribe_run_params_init(&run_params);
        run_params.language = offline_language_.empty() ? nullptr : offline_language_.c_str();
        const transcribe_status status = transcribe_run(
            session.get(), offline_samples_.data(),
            static_cast<int>(offline_samples_.size()), &run_params
        );
        if (status != TRANSCRIBE_OK) {
            throw std::runtime_error(std::string("offline run failed: ") + transcribe_status_string(status));
        }
        const char * text = transcribe_full_text(session.get());
        const char * detected = transcribe_detected_language(session.get());
        const int count = transcribe_n_segments(session.get());
        std::string segments = "[";
        for (int index = 0; index < count; ++index) {
            transcribe_segment row;
            transcribe_segment_init(&row);
            if (transcribe_get_segment(session.get(), index, &row) != TRANSCRIBE_OK) continue;
            if (segments.size() > 1) segments += ",";
            segments += "{\"t0_ms\":" + std::to_string(row.t0_ms) +
                        ",\"t1_ms\":" + std::to_string(row.t1_ms) +
                        ",\"text\":" + json_escape(row.text != nullptr ? row.text : "") + "}";
        }
        segments += "]";
        offline_samples_.clear();
        offline_active_ = false;
        return "{\"text\":" + json_escape(text != nullptr ? text : "") +
               ",\"language\":" + json_escape(detected != nullptr ? detected : "") +
               ",\"segments\":" + segments + "}";
    }
};

void log_callback(transcribe_log_level, const char * message, void *) {
    if (message != nullptr) std::cerr << message;
}

std::string response(std::int64_t id, bool ok, const std::string & payload) {
    if (ok) {
        return "{\"id\":" + std::to_string(id) + ",\"ok\":true,\"result\":" + payload + "}";
    }
    return "{\"id\":" + std::to_string(id) +
           ",\"ok\":false,\"error\":{\"code\":\"request_failed\",\"message\":" +
           json_escape(payload) + "}}";
}

}  // namespace

int main(int argc, char ** argv) {
    fs::path model_root;
    for (int index = 1; index < argc; ++index) {
        if (std::string(argv[index]) == "--model-root" && index + 1 < argc) {
            model_root = fs::u8path(argv[++index]);
        } else {
            std::cerr << "usage: MeThemLiveRuntime --model-root PATH\n";
            return 2;
        }
    }
    if (model_root.empty() || !fs::is_directory(model_root)) {
        std::cerr << "model root is missing\n";
        return 2;
    }
    transcribe_log_set(log_callback, nullptr);
    const transcribe_status backends = transcribe_init_backends_default();
    if (backends != TRANSCRIBE_OK) {
        std::cerr << "backend initialization failed: " << transcribe_status_string(backends) << '\n';
        return 3;
    }
    Runtime runtime(model_root);
    while (std::cin.good()) {
        std::string line;
        bool got_input = false;
        bool too_large = false;
        char ch = 0;
        while (std::cin.get(ch)) {
            got_input = true;
            if (ch == '\n') break;
            if (line.size() < kMaxLineBytes) line.push_back(ch);
            else too_large = true;
        }
        if (!got_input) break;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (too_large) {
            std::cout << response(0, false, "request too large") << std::endl;
            continue;
        }
        std::int64_t id = 0;
        try {
            const Json request = Parser(line).parse();
            const Json & id_json = request.at("id");
            if (id_json.kind != Json::Kind::Number || id_json.number < 1) {
                throw std::runtime_error("positive request id is required");
            }
            id = id_json.number;
            std::cout << response(id, true, runtime.dispatch(request)) << std::endl;
        } catch (const std::exception & error) {
            std::cout << response(id, false, error.what()) << std::endl;
        }
        if (runtime.shutdown_requested()) break;
    }
    return 0;
}
