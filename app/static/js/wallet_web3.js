/**
 * AURA TRACE Browser Wallet (EIP-1193) Integration
 * Uses injected browser wallet (e.g. MetaMask) for EIP-191 personal_sign and eth_sendTransaction.
 * NEVER handles, stores, requests, or transmits private keys.
 */

(function () {
  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function showStatus(bannerId, message, level) {
    const el = document.getElementById(bannerId);
    if (!el) return;
    el.className = `alert alert-${level || "info"} small py-2 mb-3`;
    el.textContent = message;
    el.classList.remove("d-none");
  }

  async function ensureProvider() {
    if (!window.ethereum || typeof window.ethereum.request !== "function") {
      throw new Error(
        "No browser Ethereum wallet (MetaMask / EIP-1193 provider) detected in this browser."
      );
    }
    const accounts = await window.ethereum.request({ method: "eth_requestAccounts" });
    if (!accounts || accounts.length === 0) {
      throw new Error("No wallet account authorized in browser provider.");
    }
    return accounts[0];
  }

  async function postJson(url, bodyObj) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify(bodyObj),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `Request failed with HTTP ${res.status}.`);
    }
    return data;
  }

  async function sendPreparedTxViaBrowser(unsignedTx, expectedSigner) {
    const connected = await ensureProvider();
    if (expectedSigner && connected.toLowerCase() !== expectedSigner.toLowerCase()) {
      throw new Error(
        `Connected wallet ${connected} does not match expected historical signer ${expectedSigner}. Switch wallet account in MetaMask.`
      );
    }
    const chainHex = await window.ethereum.request({ method: "eth_chainId" });
    const browserChainId = parseInt(chainHex, 16);
    if (unsignedTx.chainIdInt && browserChainId !== Number(unsignedTx.chainIdInt)) {
      throw new Error(
        `Wallet network chainId=${browserChainId} does not match AURA TRACE network chainId=${unsignedTx.chainIdInt}.`
      );
    }
    const txHash = await window.ethereum.request({
      method: "eth_sendTransaction",
      params: [
        {
          from: connected,
          to: unsignedTx.to,
          data: unsignedTx.data,
          value: unsignedTx.value || "0x0",
          gas: unsignedTx.gas,
        },
      ],
    });
    return txHash;
  }

  async function reportClientError(errorUrl, code, message) {
    if (!errorUrl) return;
    try {
      await fetch(errorUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({ error_code: String(code || ""), error_message: String(message || "") }),
      });
    } catch (_ignored) {}
  }

  document.addEventListener("DOMContentLoaded", () => {
    // Watch MetaMask account or network switches live
    if (window.ethereum && typeof window.ethereum.on === "function") {
      window.ethereum.on("accountsChanged", (accounts) => {
        const msg = accounts && accounts.length
          ? `Browser wallet account changed to ${accounts[0]}. Reload or reconnect before signing.`
          : "Browser wallet disconnected.";
        showStatus("wallet-js-status", msg, "warning");
        showStatus("admin-wallet-js-status", msg, "warning");
        showStatus("event-js-status", msg, "warning");
      });
      window.ethereum.on("chainChanged", (chainHex) => {
        const cid = parseInt(chainHex, 16);
        const msg = `Browser wallet network switched to chainId=${cid} (expected AURA TRACE Hardhat chainId=31337).`;
        showStatus("wallet-js-status", msg, "warning");
        showStatus("admin-wallet-js-status", msg, "warning");
        showStatus("event-js-status", msg, "warning");
      });
    }

    // 1. Connect & Fill Wallet Input
    document.querySelectorAll("[data-connect-wallet-target]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const targetId = btn.getAttribute("data-connect-wallet-target");
        const bannerId = btn.getAttribute("data-status-banner") || "wallet-js-status";
        try {
          const account = await ensureProvider();
          const input = document.getElementById(targetId);
          if (input) input.value = account;
          document.querySelectorAll("[data-sync-admin-wallet]").forEach((el) => {
            el.value = account;
          });
          showStatus(bannerId, `Connected browser wallet: ${account}`, "success");
        } catch (err) {
          showStatus(bannerId, err.message || "Unable to connect wallet.", "warning");
        }
      });
    });

    // 2. One-click Connect + Challenge + personal_sign + Verify
    const signBtn = document.getElementById("btn-metamask-verify-wallet");
    if (signBtn) {
      signBtn.addEventListener("click", async () => {
        const bannerId = "wallet-js-status";
        const addrInput = document.getElementById("wallet_address_input");
        try {
          showStatus(bannerId, "Connecting browser wallet...", "info");
          const connected = await ensureProvider();
          if (addrInput) addrInput.value = connected;

          showStatus(bannerId, "Requesting one-time EIP-191 challenge from AURA TRACE...", "info");
          const chRes = await postJson(signBtn.getAttribute("data-challenge-url"), {
            wallet_address: connected,
          });
          const ch = chRes.challenge;

          showStatus(bannerId, "Awaiting EIP-191 personal_sign confirmation in wallet...", "info");
          const signature = await window.ethereum.request({
            method: "personal_sign",
            params: [ch.message_text, connected],
          });

          showStatus(bannerId, "Verifying cryptographic signature on server...", "info");
          await postJson(signBtn.getAttribute("data-verify-url"), {
            challenge_uuid: ch.challenge_uuid,
            signature_hex: signature,
          });

          showStatus(bannerId, "Wallet ownership verified! Reloading...", "success");
          window.location.reload();
        } catch (err) {
          showStatus(bannerId, err.message || "Wallet verification canceled or failed.", "danger");
        }
      });
    }

    // 3. Sign active pending challenge using MetaMask
    const signExistingBtn = document.getElementById("btn-sign-existing-challenge");
    if (signExistingBtn) {
      signExistingBtn.addEventListener("click", async () => {
        const bannerId = "wallet-js-status";
        try {
          const expectedWallet = signExistingBtn.getAttribute("data-expected-wallet");
          const challengeUuid = signExistingBtn.getAttribute("data-challenge-uuid");
          const verifyUrl = signExistingBtn.getAttribute("data-verify-url");
          const msgEl = document.getElementById("pending-challenge-message");
          const messageText = msgEl ? msgEl.textContent : "";

          const connected = await ensureProvider();
          if (connected.toLowerCase() !== expectedWallet.toLowerCase()) {
            throw new Error(
              `Connected wallet ${connected} differs from bound challenge wallet ${expectedWallet}.`
            );
          }
          const signature = await window.ethereum.request({
            method: "personal_sign",
            params: [messageText, connected],
          });
          await postJson(verifyUrl, {
            challenge_uuid: challengeUuid,
            signature_hex: signature,
          });
          showStatus(bannerId, "Signature verified! Reloading...", "success");
          window.location.reload();
        } catch (err) {
          showStatus(bannerId, err.message || "Signing failed.", "danger");
        }
      });
    }

    // 4. Admin Role Grant / Revoke via Browser Wallet
    document.querySelectorAll("[data-admin-gov-btn]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const bannerId = "admin-wallet-js-status";
        try {
          const prepareUrl = btn.getAttribute("data-prepare-url");
          const confirmTpl = btn.getAttribute("data-confirm-url-template");
          const adminAddrInput = document.getElementById("admin_signer_wallet");
          const connected = await ensureProvider();
          if (adminAddrInput && !adminAddrInput.value.trim()) {
            adminAddrInput.value = connected;
          }
          const adminWallet = (adminAddrInput ? adminAddrInput.value : connected).trim();

          showStatus(bannerId, "Simulating role governance transaction on AuraTraceRegistry...", "info");
          const prep = await postJson(prepareUrl, { admin_wallet_address: adminWallet });
          const govUuid = prep.prepared.governance_event_uuid;
          const unsignedTx = prep.prepared.unsigned_tx;

          showStatus(bannerId, "Awaiting Admin signature in MetaMask...", "info");
          const txHash = await sendPreparedTxViaBrowser(unsignedTx, adminWallet);

          showStatus(bannerId, `Transaction submitted (${txHash.slice(0, 12)}...). Confirming receipt...`, "info");
          const confirmUrl = confirmTpl.replace("__GOV_UUID__", encodeURIComponent(govUuid));
          await postJson(confirmUrl, { tx_hash: txHash });

          showStatus(bannerId, "On-chain role governance confirmed! Reloading...", "success");
          window.location.reload();
        } catch (err) {
          showStatus(bannerId, err.message || "Admin wallet governance failed.", "danger");
        }
      });
    });

    // 5. Anchor Operational Event via Browser Wallet (Prepare -> eth_sendTransaction -> Confirm)
    document.querySelectorAll("[data-anchor-event-btn]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const bannerId = btn.getAttribute("data-status-banner") || "event-js-status";
        const prepareUrl = btn.getAttribute("data-prepare-url");
        const confirmUrl = btn.getAttribute("data-confirm-url");
        const errorUrl = btn.getAttribute("data-error-url");
        try {
          showStatus(bannerId, "Verifying integrity, dependencies, and simulating contract call...", "info");
          const prep = await postJson(prepareUrl, {});
          const prepared = prep.prepared;

          showStatus(
            bannerId,
            `Prepared ${prepared.target_function}. Requesting signature from ${prepared.signer_address}...`,
            "info"
          );
          let txHash;
          try {
            txHash = await sendPreparedTxViaBrowser(prepared.unsigned_tx, prepared.signer_address);
          } catch (walletErr) {
            const errCode = walletErr && walletErr.code ? String(walletErr.code) : "";
            const errMsg = walletErr && walletErr.message ? walletErr.message : "Wallet signing canceled.";
            await reportClientError(errorUrl, errCode, errMsg);
            throw walletErr;
          }

          showStatus(bannerId, `Tx broadcast (${txHash.slice(0, 12)}...). Waiting for receipt verification...`, "info");
          await postJson(confirmUrl, { tx_hash: txHash });

          showStatus(bannerId, "Event anchored and confirmed on-chain! Reloading...", "success");
          window.location.reload();
        } catch (err) {
          showStatus(bannerId, err.message || "Anchoring failed.", "danger");
        }
      });
    });
  });
})();
