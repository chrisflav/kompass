// The WebAuthn half of the sign-in pages: a form marked `data-webauthn-form`
// asks its `data-options-url` for a challenge, has the browser sign it with a
// security key, and submits the signed answer in its `credential` field. The
// server checks everything; this only converts between the browser's binary
// buffers and the base64url strings the server speaks.
//
// A form also marked `data-webauthn-create` registers a new key instead, as the
// setup of a mandatory second factor does, and submits the key's attestation.
//
// A form marked `data-autostart` asks the key once, as the page loads. When
// that (or any) attempt fails, the error shows, the button reads its
// `data-retry-label` and the other methods open; nothing asks again by itself.
//
// The error says what failed. Its translated texts come from the page: the
// `data-webauthn-error` element holds the one for a key that gave no answer
// and carries the others as `data-msg-*` attributes, with `{status}`, `{host}`,
// `{rp_id}` and `{name}` filled in here.
(function () {
  "use strict";

  var supported = !!(window.PublicKeyCredential && navigator.credentials);

  function toBytes(base64url) {
    var base64 = base64url.replace(/-/g, "+").replace(/_/g, "/");
    var binary = atob(base64 + "===".slice((base64.length + 3) % 4));
    var bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes.buffer;
  }

  function toBase64url(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = "";
    for (var i = 0; i < bytes.length; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function requestOptions(publicKey) {
    publicKey.challenge = toBytes(publicKey.challenge);
    (publicKey.allowCredentials || []).forEach(function (c) {
      c.id = toBytes(c.id);
    });
    return publicKey;
  }

  function creationOptions(publicKey) {
    publicKey.challenge = toBytes(publicKey.challenge);
    publicKey.user.id = toBytes(publicKey.user.id);
    (publicKey.excludeCredentials || []).forEach(function (c) {
      c.id = toBytes(c.id);
    });
    return publicKey;
  }

  function attestationJSON(credential) {
    var r = credential.response;
    return {
      id: credential.id,
      rawId: toBase64url(credential.rawId),
      type: credential.type,
      response: {
        clientDataJSON: toBase64url(r.clientDataJSON),
        attestationObject: toBase64url(r.attestationObject),
        transports: r.getTransports ? r.getTransports() : [],
      },
      clientExtensionResults: credential.getClientExtensionResults(),
    };
  }

  function assertionJSON(credential) {
    var r = credential.response;
    return {
      id: credential.id,
      rawId: toBase64url(credential.rawId),
      type: credential.type,
      response: {
        clientDataJSON: toBase64url(r.clientDataJSON),
        authenticatorData: toBase64url(r.authenticatorData),
        signature: toBase64url(r.signature),
        userHandle: r.userHandle ? toBase64url(r.userHandle) : null,
      },
      clientExtensionResults: credential.getClientExtensionResults(),
    };
  }

  // An error of our own, told apart from the browser's by its `name`.
  function failure(name, message) {
    var err = new Error(message);
    err.name = name;
    return err;
  }

  // Which `data-msg-*` text describes `err`, and what to fill into it.
  function describe(err, rpId) {
    var name = (err && err.name) || "Error";
    switch (name) {
      case "OptionsError":
        return ["msgOptions", { status: err.status }];
      case "NotAllowedError":
        return ["msgNotAllowed", {}];
      case "SecurityError":
        return ["msgSecurity", { host: window.location.hostname, rp_id: rpId || "?" }];
      case "InvalidStateError":
        return ["msgInvalidState", {}];
      case "NotSupportedError":
        return ["msgNotSupported", {}];
      case "UnsupportedBrowser":
        return ["msgUnsupported", {}];
      case "NoAnswer":
        return [null, {}];
      default:
        return ["msgFallback", { name: name }];
    }
  }

  function fill(text, values) {
    return text.replace(/\{(\w+)\}/g, function (match, key) {
      return Object.prototype.hasOwnProperty.call(values, key) ? String(values[key]) : match;
    });
  }

  function showError(form, err, rpId) {
    var described = describe(err, rpId);
    document.querySelectorAll("[data-webauthn-error]").forEach(function (el) {
      if (el.dataset.msgDefault === undefined) {
        el.dataset.msgDefault = el.textContent;
      }
      var text = (described[0] && el.dataset[described[0]]) || el.dataset.msgDefault;
      el.textContent = fill(text, described[1]);
      el.hidden = false;
    });
    document.querySelectorAll("details[data-alternatives]").forEach(function (el) {
      el.open = true;
    });
    var button = form.querySelector("button");
    if (form.dataset.retryLabel && button) {
      button.textContent = form.dataset.retryLabel;
    }
  }

  if (supported) {
    document.querySelectorAll("[data-webauthn]").forEach(function (el) {
      el.hidden = false;
    });
  }

  document.querySelectorAll("form[data-webauthn-form]").forEach(function (form) {
    var create = form.hasAttribute("data-webauthn-create");
    form.addEventListener("submit", function (event) {
      if (form.elements.credential.value) {
        return;
      }
      event.preventDefault();
      if (!supported) {
        showError(form, failure("UnsupportedBrowser", "no WebAuthn in this browser"));
        return;
      }
      var rpId = null;
      fetch(form.dataset.optionsUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRFToken": form.elements.csrfmiddlewaretoken.value },
      })
        .then(function (response) {
          if (!response.ok) {
            var err = failure("OptionsError", "options request failed with HTTP " + response.status);
            err.status = response.status;
            throw err;
          }
          return response.json();
        })
        .then(function (options) {
          if (create) {
            rpId = options.publicKey.rp && options.publicKey.rp.id;
            return navigator.credentials.create({ publicKey: creationOptions(options.publicKey) });
          }
          rpId = options.publicKey.rpId;
          return navigator.credentials.get({ publicKey: requestOptions(options.publicKey) });
        })
        .then(function (credential) {
          if (!credential) {
            throw failure("NoAnswer", "the browser returned no credential");
          }
          var answer = create ? attestationJSON(credential) : assertionJSON(credential);
          form.elements.credential.value = JSON.stringify(answer);
          form.submit();
        })
        .catch(function (err) {
          console.error("WebAuthn failed:", err);
          showError(form, err, rpId);
        });
    });
    if (form.hasAttribute("data-autostart")) {
      form.requestSubmit();
    }
  });
})();
