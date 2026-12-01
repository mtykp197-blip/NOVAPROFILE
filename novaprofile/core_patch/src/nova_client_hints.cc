// NOVA Profile Core -- the client hints the request carries.
//
// The reasoning behind this file is in nova_client_hints.h.

#include "nova_client_hints.h"

#include <optional>
#include <string>
#include <vector>

#include "base/json/json_reader.h"
#include "base/logging.h"
#include "base/values.h"
#include "net/http/http_request_headers.h"
#include "third_party/blink/public/common/user_agent/user_agent_metadata.h"
#include "third_party/blink/renderer/core/nova/nova_core_config.h"

namespace content {
namespace {

// The metadata, once it has been read.
//
// The profile is read once, during the startup, and the result is kept
// here.  The client hints are attached to every request, and reading the
// document again for each of them would mean parsing a JSON document
// on the IO thread for the sake of every navigation -- and the IO thread
// is not allowed to wait on the disk.
std::optional<blink::UserAgentMetadata>& CachedMetadata() {
  static std::optional<blink::UserAgentMetadata>* const metadata =
      new std::optional<blink::UserAgentMetadata>();
  return *metadata;
}

bool& MetadataLoaded() {
  static bool* const loaded = new bool(false);
  return *loaded;
}

// The brand list of the profile.
//
// The list is a list of pairs: a brand and a version.  The version is
// the *major* version for the brand list and the *full* version for the
// full version list, which is what the two lists are for.
std::vector<blink::UserAgentBrandVersion> ReadBrands(
    const base::DictValue& dict,
    const char* key) {
  std::vector<blink::UserAgentBrandVersion> brands;
  const base::Value* value = dict.Find(key);
  if (!value || !value->is_list()) {
    return brands;
  }
  for (const base::Value& item : value->GetList()) {
    if (!item.is_dict()) {
      continue;
    }
    const base::DictValue& entry = item.GetDict();
    const base::Value* brand = entry.Find("brand");
    const base::Value* version = entry.Find("version");
    if (!brand || !brand->is_string() || !version || !version->is_string()) {
      continue;
    }
    brands.emplace_back(brand->GetString(), version->GetString());
  }
  return brands;
}

// A string field, or an empty string when it is not there.
//
// The client hints are optional: a profile that describes a handset
// does not always describe its bitness, and a hint that is not sent is
// better than a hint that is wrong.
std::string ReadStringOrEmpty(const base::DictValue& dict, const char* key) {
  const base::Value* value = dict.Find(key);
  if (!value || !value->is_string()) {
    return std::string();
  }
  return value->GetString();
}

bool ReadBoolOr(const base::DictValue& dict,
                 const char* key,
                 bool fallback) {
  const base::Value* value = dict.Find(key);
  if (!value || !value->is_bool()) {
    return fallback;
  }
  return value->GetBool();
}

// Reads the metadata out of the profile document.
//
// The document is the one the browser process read at the startup.  It
// is parsed here, once, and the result is kept.
void Load() {
  if (MetadataLoaded()) {
    return;
  }

  const std::string document = nova::ReadBrowserConfigDocument();
  if (document.empty()) {
    // The document is not there *yet*.
    //
    // The browser process reads the profile during its startup and
    // hands the document over afterwards, but a hook can be reached
    // before that hand-over happens -- the first navigation of the
    // first profile is the one that gets there first.  Caching the
    // empty answer here would leave the browser with its own hints for
    // the rest of its life, and the profile would announce a Windows
    // desktop in the client hints while its user agent announces a
    // handset.  So the empty answer is not cached: the next call asks
    // again.
    return;
  }

  // The document is there, and it is the one answer from now on.
  MetadataLoaded() = true;

  std::optional<base::DictValue> root =
      base::JSONReader::ReadDict(document, base::JSON_PARSE_RFC);
  if (!root) {
    LOG(ERROR) << "NOVA: the client hints could not be read: the profile "
                  "configuration is not a JSON object";
    return;
  }

  // The user agent data holds the brand list, the platform and the
  // mobile flag.  It is the same block the JavaScript layer reads, so
  // the hints on the wire and the hints the page sees come from the
  // same place.
  const base::Value* uad_value = root->Find("user_agent_data");
  if (!uad_value || !uad_value->is_dict()) {
    // Older profiles carried the block under the navigator.
    const base::Value* navigator = root->Find("navigator");
    if (!navigator || !navigator->is_dict()) {
      return;
    }
    const base::Value* nested = navigator->GetDict().Find("user_agent_data");
    if (!nested || !nested->is_dict()) {
      return;
    }
    uad_value = nested;
  }
  const base::DictValue& uad = uad_value->GetDict();

  blink::UserAgentMetadata metadata;
  metadata.brand_version_list = ReadBrands(uad, "brands");
  metadata.brand_full_version_list = ReadBrands(uad, "full_version_list");
  metadata.platform = ReadStringOrEmpty(uad, "platform");
  metadata.platform_version = ReadStringOrEmpty(uad, "platform_version");
  metadata.architecture = ReadStringOrEmpty(uad, "architecture");
  metadata.model = ReadStringOrEmpty(uad, "model");
  metadata.bitness = ReadStringOrEmpty(uad, "bitness");
  metadata.mobile = ReadBoolOr(uad, "mobile", false);
  metadata.wow64 = ReadBoolOr(uad, "wow64", false);

  // The full version is the version of the browser the profile claims
  // to be.  It is not in the user agent data block -- it is the version
  // of the browser the profile was generated for.
  const base::Value* version_value = root->Find("browser_version");
  if (version_value && version_value->is_dict()) {
    metadata.full_version = ReadStringOrEmpty(version_value->GetDict(), "full_version");
    if (metadata.full_version.empty()) {
      metadata.full_version =
          ReadStringOrEmpty(version_value->GetDict(), "full");
    }
    if (metadata.full_version.empty()) {
      metadata.full_version =
          ReadStringOrEmpty(version_value->GetDict(), "version");
    }
  }

  if (metadata.brand_version_list.empty() && metadata.platform.empty()) {
    // The profile does not describe the client hints at all.  Chromium's
    // own hints are then the right ones.
    return;
  }

  CachedMetadata() = std::move(metadata);
}

}  // namespace

bool HasNovaUserAgentMetadata() {
  Load();
  return CachedMetadata().has_value();
}

std::optional<blink::UserAgentMetadata> GetNovaUserAgentMetadata() {
  Load();
  return CachedMetadata();
}

std::vector<std::pair<std::string, std::string>> GetNovaClientHints() {
  std::vector<std::pair<std::string, std::string>> hints;
  if (!HasNovaUserAgentMetadata()) {
    return hints;
  }

  const blink::UserAgentMetadata& metadata = GetNovaUserAgentMetadata().value();

  // The low-entropy hints.  Chromium sends these on every request
  // already, and the profile's values replace the host's.
  if (!metadata.platform.empty()) {
    hints.emplace_back("Sec-CH-UA-Platform", "\"" + metadata.platform + "\"");
  }
  if (metadata.mobile) {
    hints.emplace_back("Sec-CH-UA-Mobile", "?1");
  } else {
    hints.emplace_back("Sec-CH-UA-Mobile", "?0");
  }

  // The high-entropy hints.
  //
  // Chromium sends these only after the server has asked for them.  A
  // profile cannot afford that: the description of the device has to
  // be the same in every place it appears, and the server's asking is
  // not something the profile can predict.
  //
  // A request that carries "Android 16" in the user agent and only
  // "Android" in the hints describes two different machines to a site
  // that reads both, and the deduction the site draws from that is the
  // one it draws from a spoofed browser.
  if (!metadata.platform_version.empty()) {
    hints.emplace_back("Sec-CH-UA-Platform-Version",
                        metadata.platform_version);
  }
  if (!metadata.architecture.empty()) {
    hints.emplace_back("Sec-CH-UA-Arch", metadata.architecture);
  }
  if (!metadata.bitness.empty()) {
    hints.emplace_back("Sec-CH-UA-Bitness", metadata.bitness);
  }
  if (!metadata.model.empty()) {
    hints.emplace_back("Sec-CH-UA-Model", metadata.model);
  }
  if (!metadata.full_version.empty()) {
    hints.emplace_back("Sec-CH-UA-Full-Version", metadata.full_version);
  }
  if (!metadata.brand_full_version_list.empty()) {
    std::string list;
    for (const blink::UserAgentBrandVersion& brand :
         metadata.brand_full_version_list) {
      if (!list.empty()) {
        list += ", ";
      }
      list += "\"" + brand.brand + "\";v=\"" + brand.version + "\"";
    }
    if (!list.empty()) {
      hints.emplace_back("Sec-CH-UA-Full-Version-List", list);
    }
  }

  return hints;
}

void AddNovaClientHints(std::vector<std::pair<std::string, std::string>>* hints) {
  if (hints == nullptr || !HasNovaUserAgentMetadata()) {
    return;
  }

  for (const auto& hint : GetNovaClientHints()) {
    // The profile's value replaces the host's: a request that carries
    // both names two machines.
    bool replaced = false;
    for (auto& existing : *hints) {
      if (existing.first == hint.first) {
        existing.second = hint.second;
        replaced = true;
        break;
      }
    }
    if (!replaced) {
      hints->push_back(hint);
    }
  }
}

void SetNovaClientHintsOnHeaders(net::HttpRequestHeaders* headers) {
  if (headers == nullptr || !HasNovaUserAgentMetadata()) {
    return;
  }

  for (const auto& hint : GetNovaClientHints()) {
    // ``SetHeader`` replaces whatever Chromium wrote, so the header
    // carries the profile's value and not the host's.
    headers->SetHeader(hint.first, hint.second);
  }
}

}  // namespace content