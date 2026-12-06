"""Fixed trusted document publication code shared by the two media adapters."""

import json

# Installed only in a guarded page. The nonce binds the clock sample and reveal
# to this document even if the same tokenized URL is reloaded.
GATE = """
const publicationDocument = crypto.randomUUID();
window.postcardPublicationSample = () => [publicationDocument, performance.now()];
window.postcardPublish = (nonce, cutoff) => {
    if (nonce !== publicationDocument || !document.body.hasAttribute('data-prepared')
        || !readyToPublish() || !(performance.now() < cutoff)) return false;
    document.body.removeAttribute('data-prepared');
    return true;
};
"""


def publication_expression(url, nonce=None, cutoff=None):
    match = f"window === window.top && location.href === {json.dumps(url)}"
    if nonce is None:
        return f"({match}) ? window.postcardPublicationSample?.() : null"
    return (
        f"({match}) && window.postcardPublish?.("
        f"{json.dumps(nonce)}, {json.dumps(cutoff, allow_nan=False)}) === true"
    )
