// NOVA Profile Core -- the client hints the request carries.
//
// The reasoning behind this file is in nova_client_hints.cc.

#ifndef CONTENT_BROWSER_NOVA_NOVA_CLIENT_HINTS_H_
#define CONTENT_BROWSER_NOVA_NOVA_CLIENT_HINTS_H_

#include <optional>
#include <string>
#include <utility>
#include <vector>

#include "net/http/http_request_headers.h"
#include "third_party/blink/public/common/user_agent/user_agent_metadata.h"

namespace content {

// The client hints the profile declares, for the browser process.
//
// A profile describes a device, and the client hints are how the device
// describes itself to a server.  The browser's own hints describe the
// machine it runs on -- a Windows desktop, at the version of the binary.
//
// A request that carries a Windows user agent next to an Android user
// agent -- or a Windows platform next to an Android user agent -- is
// the oldest fingerprint there is, and every detection site looks for
// it first.  The hints have to be the profile's.
//
// This returns nothing when the browser was not started with a profile,
// and the caller then leaves Chromium's own hints alone: a browser that
// was given no profile is an ordinary browser.
//
// The metadata is the *user agent* half of the hints: the brand list,
// the platform, the mobile flag, the platform version, the model, the
// architecture and the bitness.  The other hints -- the viewport, the
// device memory, the network quality -- belong to the machine rather
// than to the device, and they stay as they are.
std::optional<blink::UserAgentMetadata> GetNovaUserAgentMetadata();

// Whether the profile declares its own client hints.
bool HasNovaUserAgentMetadata();

// ---------------------------------------------------------------------------
// The hints that must be on every request.
//
// Chromium sends the high-entropy hints -- the platform version, the
// architecture, the bitness, the model, the full version list -- only
// after the server has asked for them in its ``Accept-CH`` answer.
//
// That is a *privacy* mechanism: the server asks, and the browser says
// whether it may.  For a profile it is a problem, because the profile's
// description of the machine has to be the *same* description in every
// place it appears.
//
// A request that carries the user agent -- "Android 16" -- and a client
// hints header that says only "Android" describes two different machines
// to a site that reads both.  The site reads the user agent as a
// handset on a particular release of Android, and the hints as a
// handset whose release nobody said, and the two readings do not
// agree -- and the site that reads them together concludes that the
// browser is not what it says it is.
//
// The server asks for the hints when it wants them, and does not when
// it does not, so the same profile sends a *different* set of hints
// from one request to the next.  That is the worst kind of
// inconsistency: it is invisible in a single sample and visible in a
// series of them.
//
// The hints of the profile therefore go on every request.  The privacy
// mechanism is a rule about what a *browser* may reveal about the
// machine it runs on; a profile has no machine to reveal, and its
// description of the device is the whole of what it is.
// ---------------------------------------------------------------------------

// The hints the profile carries, as the name and the value of each.
//
// Only the hints the profile actually describes are returned: a hint
// that the profile leaves out stays out, because a profile that names
// a hint it does not have is describing a browser it is not.
//
// The list is empty when the profile is not loaded, and the caller
// keeps the host's own hints then.
std::vector<std::pair<std::string, std::string>> GetNovaClientHints();

// Adds the profile's hints to a list of hints that is being built.
//
// The hints of the profile *replace* the host's: the host's describe
// the desktop the browser runs on, and the profile's describe the
// device it claims to be.  A request that carries both is a request
// that names two machines.
//
// A hint that is already in the list is not added twice, and the
// profile's value wins when the two disagree.
void AddNovaClientHints(std::vector<std::pair<std::string, std::string>>* hints);

// Sets the profile's hints on a request's headers.
//
// The hints are *set*, not added: Chromium writes its own value into
// the header first, and the profile's value replaces it.  A header
// that carries both is a header that names two machines.
//
// The headers are only touched when the profile carries the hint, so
// a profile that leaves a hint out leaves the host's out as well.
void SetNovaClientHintsOnHeaders(net::HttpRequestHeaders* headers);

}  // namespace content

#endif  // CONTENT_BROWSER_NOVA_NOVA_CLIENT_HINTS_H_