document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("pdf-form");
    const dropZone = document.getElementById("drop-zone");
    const fileInput = document.getElementById("file-input");
    const uploadContent = document.getElementById("upload-content");
    const fileInfo = document.getElementById("file-info");
    const fileName = document.getElementById("file-name");
    const fileSize = document.getElementById("file-size");
    const removeFile = document.getElementById("remove-file");
    const submitBtn = document.getElementById("submit-btn");
    const modeSelect = document.getElementById("mode-select");
    const fieldTarget = document.getElementById("field-target");
    const fieldPages = document.getElementById("field-pages");
    const compressionSlider = document.getElementById("compression-pct");
    const compressionDisplay = document.getElementById("compression-display");
    const compressionEstimate = document.getElementById("compression-estimate");
    const pagesInput = document.getElementById("pages-per-part");
    const errorAlert = document.getElementById("error-alert");
    const successAlert = document.getElementById("success-alert");
    const statsRow = document.getElementById("stats-row");
    const statOriginal = document.getElementById("stat-original");
    const statTarget = document.getElementById("stat-target");
    const statTargetLabel = document.getElementById("stat-target-label");
    const statRatio = document.getElementById("stat-ratio");
    const statBadge = document.getElementById("stat-badge");
    const proposalCard = document.getElementById("proposal-card");
    const proposalMessage = document.getElementById("proposal-message");
    const proposalPartsSelect = document.getElementById("proposal-parts-select");
    const proposalPartsHint = document.getElementById("proposal-parts-hint");
    const proposalPages = document.getElementById("proposal-pages");
    const proposalPerPart = document.getElementById("proposal-per-part");
    const proposalAccept = document.getElementById("proposal-accept");
    const proposalSingle = document.getElementById("proposal-single");
    const proposalCancel = document.getElementById("proposal-cancel");
    const resultsCard = document.getElementById("results-card");
    const resultsBody = document.getElementById("results-body");
    const progressPanel = document.getElementById("progress-panel");
    const progressLabel = document.getElementById("progress-label");
    const progressPct = document.getElementById("progress-pct");
    const progressFill = document.getElementById("progress-fill");

    let selectedFile = null;
    let uploadId = null;
    let pendingSplit = null;
    let isProcessing = false;
    let handledJobId = null;
    let serverEstimate = null;
    let estimateDebounce = null;
    let estimateRequestId = 0;
    let backgroundUploadPromise = null;

    const UPLOAD_WEIGHT = 35;
    const POLL_INTERVAL_MS = 500;

    function formatMo(mb) {
        return mb < 10 ? mb.toFixed(2) : mb.toFixed(1);
    }

    function formatEstimateFromServer(data) {
        const { estimated_mb, low_mb, high_mb, target_mb } = data;
        let rangeStr;
        if (high_mb - low_mb < 0.8) {
            rangeStr = `~${formatMo(estimated_mb)} Mo`;
        } else {
            rangeStr = `~${formatMo(low_mb)}–${formatMo(high_mb)} Mo`;
        }
        return { rangeStr, targetStr: formatMo(target_mb) };
    }

    function showEstimatePending(message) {
        if (!selectedFile) return;
        const originalMb = selectedFile.size / (1024 * 1024);
        const targetMb = getTargetSizeMb();
        compressionEstimate.className = "compression-estimate";
        compressionEstimate.innerHTML = `
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
            ${originalMb.toFixed(2)} Mo — ${message}
            <span class="estimate-ceil">(cible max ${formatMo(targetMb)} Mo)</span>`;
        updateStats({
            original: formatSize(selectedFile.size),
            target: "…",
            targetLabel: "Résultat attendu",
            ratio: "—",
            status: "Analyse",
            badgeClass: "",
        });
    }

    function renderServerEstimate(data) {
        if (!selectedFile) return;
        const originalMb = selectedFile.size / (1024 * 1024);
        const { rangeStr, targetStr } = formatEstimateFromServer(data);
        compressionEstimate.className = "compression-estimate has-estimate";
        compressionEstimate.innerHTML = `
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
            ${originalMb.toFixed(2)} Mo → <strong>${rangeStr}</strong> attendu
            <span class="estimate-ceil">(cible max ${targetStr} Mo · ${data.sampled_pages} pages échantillonnées)</span>`;
        updateStats({
            original: formatSize(selectedFile.size),
            target: rangeStr,
            targetLabel: "Résultat attendu",
            ratio: "—",
            status: "Prêt",
            badgeClass: "",
        });
    }

    function updateEstimatePlaceholder() {
        if (!selectedFile) {
            compressionEstimate.className = "compression-estimate";
            compressionEstimate.innerHTML = `
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
                Sélectionnez un fichier pour voir le résultat attendu`;
            return;
        }
        if (modeSelect.value === "split") {
            compressionEstimate.className = "compression-estimate";
            compressionEstimate.innerHTML = `
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
                Mode découpe — pas d'estimation de compression`;
            return;
        }
        if (serverEstimate) {
            renderServerEstimate(serverEstimate);
            return;
        }
        const originalMb = selectedFile.size / (1024 * 1024);
        const targetMb = getTargetSizeMb();
        compressionEstimate.className = "compression-estimate";
        compressionEstimate.innerHTML = `
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
            ${originalMb.toFixed(2)} Mo — analyse en attente
            <span class="estimate-ceil">(cible max ${formatMo(targetMb)} Mo)</span>`;
    }

    async function fetchServerEstimate() {
        if (!uploadId || !selectedFile || modeSelect.value === "split") {
            updateEstimatePlaceholder();
            return;
        }
        const reqId = ++estimateRequestId;
        const targetMb = getTargetSizeMb();
        showEstimatePending("calcul en cours…");
        try {
            const url =
                `/api/estimate?upload_id=${encodeURIComponent(uploadId)}` +
                `&target_size_mb=${targetMb.toFixed(3)}`;
            const res = await fetch(url);
            const data = await res.json();
            if (reqId !== estimateRequestId) return;
            if (!res.ok) throw new Error(data.error || "Erreur estimation");
            serverEstimate = data;
            renderServerEstimate(data);
        } catch {
            if (reqId !== estimateRequestId) return;
            serverEstimate = null;
            updateEstimatePlaceholder();
        }
    }

    function scheduleEstimateRefresh() {
        clearTimeout(estimateDebounce);
        estimateDebounce = setTimeout(() => fetchServerEstimate(), 350);
    }

    async function startBackgroundUpload(file) {
        backgroundUploadPromise = uploadFileXHR(file, { silent: true });
        try {
            const up = await backgroundUploadPromise;
            if (selectedFile !== file) return;
            uploadId = up.upload_id;
            await fetchServerEstimate();
        } catch {
            if (selectedFile === file) {
                serverEstimate = null;
                updateEstimatePlaceholder();
            }
        } finally {
            backgroundUploadPromise = null;
        }
    }

    function sleep(ms) {
        return new Promise((resolve) => setTimeout(resolve, ms));
    }

    function formatSize(bytes) {
        if (bytes < 1024) return bytes + " o";
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " Ko";
        return (bytes / (1024 * 1024)).toFixed(2) + " Mo";
    }

    function getCompressionPct() {
        return parseInt(compressionSlider.value, 10);
    }

    function getTargetSizeMb() {
        if (!selectedFile) return null;
        const pct = getCompressionPct();
        const originalMb = selectedFile.size / (1024 * 1024);
        return Math.max(0.1, originalMb * (1 - pct / 100));
    }

    function updateCompressionDisplay() {
        const pct = getCompressionPct();
        compressionDisplay.textContent = pct + "%";
        const ratio = (pct - 10) / (95 - 10) * 100;
        compressionSlider.style.background =
            `linear-gradient(to right, #1d4ed8 ${ratio}%, var(--border) ${ratio}%)`;
        serverEstimate = null;
        if (uploadId && modeSelect.value !== "split") {
            scheduleEstimateRefresh();
        } else {
            updateEstimatePlaceholder();
            if (selectedFile && modeSelect.value !== "split") {
                updateStats({
                    original: formatSize(selectedFile.size),
                    target: "…",
                    targetLabel: "Résultat attendu",
                    ratio: "—",
                    status: uploadId ? "Prêt" : "Analyse",
                    badgeClass: "",
                });
            }
        }
    }

    compressionSlider.addEventListener("input", updateCompressionDisplay);

    function updateModeFields() {
        const mode = modeSelect.value;
        fieldTarget.classList.toggle("hidden", mode === "split");
        fieldPages.classList.toggle("hidden", mode === "compress");
        serverEstimate = null;
        if (uploadId && mode !== "split") scheduleEstimateRefresh();
        else updateEstimatePlaceholder();
    }

    modeSelect.addEventListener("change", updateModeFields);

    function setFile(file) {
        if (!file || !file.name.toLowerCase().endsWith(".pdf")) {
            showError("Veuillez sélectionner un fichier PDF.");
            return;
        }
        selectedFile = file;
        uploadId = null;
        serverEstimate = null;
        estimateRequestId += 1;
        fileName.textContent = file.name;
        fileSize.textContent = formatSize(file.size);
        uploadContent.setAttribute("hidden", "");
        fileInfo.removeAttribute("hidden");
        submitBtn.disabled = false;
        hideProposal();
        hideAlerts();
        showEstimatePending("envoi du fichier…");
        startBackgroundUpload(file);
    }

    function clearFile() {
        stopPolling();
        isProcessing = false;
        handledJobId = null;
        clearTimeout(estimateDebounce);
        estimateRequestId += 1;
        backgroundUploadPromise = null;
        serverEstimate = null;
        if (uploadId) {
            fetch("/api/upload/" + uploadId, { method: "DELETE" }).catch(() => {});
        }
        selectedFile = null;
        uploadId = null;
        pendingSplit = null;
        fileInput.value = "";
        uploadContent.removeAttribute("hidden");
        fileInfo.setAttribute("hidden", "");
        submitBtn.disabled = true;
        hideProposal();
        hideProgress();
        hideAlerts();
        statsRow.setAttribute("hidden", "");
        resultsBody.innerHTML = "";
        resultsCard.setAttribute("hidden", "");
        updateEstimatePlaceholder();
    }

    dropZone.addEventListener("click", (e) => {
        if (!e.target.closest("#remove-file")) fileInput.click();
    });

    fileInput.addEventListener("change", () => {
        if (fileInput.files.length) setFile(fileInput.files[0]);
    });

    removeFile.addEventListener("click", (e) => {
        e.stopPropagation();
        clearFile();
    });

    dropZone.addEventListener("dragover", (e) => {
        e.preventDefault();
        dropZone.classList.add("dragover");
    });

    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));

    dropZone.addEventListener("drop", (e) => {
        e.preventDefault();
        dropZone.classList.remove("dragover");
        if (e.dataTransfer.files.length) setFile(e.dataTransfer.files[0]);
    });

    function showError(msg) {
        errorAlert.textContent = msg;
        errorAlert.hidden = false;
        successAlert.hidden = true;
    }

    function showSuccess(msg) {
        successAlert.textContent = msg;
        successAlert.hidden = false;
        errorAlert.hidden = true;
    }

    function hideAlerts() {
        errorAlert.hidden = true;
        successAlert.hidden = true;
    }

    function showProgress(pct, message) {
        progressPanel.hidden = false;
        const p = Math.min(100, Math.max(0, Math.round(pct)));
        progressFill.style.width = p + "%";
        progressPct.textContent = p + "%";
        progressLabel.textContent = message;
    }

    function hideProgress() {
        progressPanel.hidden = true;
        progressFill.style.width = "0%";
        progressPct.textContent = "0%";
    }

    function setLoading(loading) {
        submitBtn.disabled = loading || !selectedFile;
        submitBtn.classList.toggle("is-loading", loading);
        const proposalBtns = [proposalAccept, proposalSingle, proposalCancel];
        proposalBtns.forEach((btn) => {
            if (btn) {
                btn.disabled = loading;
                btn.classList.toggle("is-loading", loading);
            }
        });
        if (proposalPartsSelect) proposalPartsSelect.disabled = loading;
        modeSelect.disabled = loading;
        compressionSlider.disabled = loading;
    }

    function applySplitPlan(data, partsCount) {
        const totalPages = data.total_pages;
        const targetMb = data.target_size_mb;
        const minParts = window.APP_CONFIG.minSuggestedParts || 2;
        const maxParts = window.APP_CONFIG.maxSuggestedParts || 3;
        const parts = Math.max(minParts, Math.min(partsCount, maxParts));
        const pagesPerPart = Math.max(1, Math.ceil(totalPages / parts));
        const actualParts = Math.ceil(totalPages / pagesPerPart);
        const perPartMb = actualParts > 0 ? (targetMb / actualParts).toFixed(2) : targetMb;

        proposalPages.textContent = pagesPerPart + " / " + totalPages + " pages";
        proposalPerPart.textContent = perPartMb + " Mo";

        return { parts: actualParts, pagesPerPart };
    }

    function populatePartsSelect(data) {
        const minParts = window.APP_CONFIG.minSuggestedParts || 2;
        const maxParts = window.APP_CONFIG.maxSuggestedParts || 3;
        const suggested = data.suggested_parts || maxParts;
        proposalPartsSelect.innerHTML = "";

        for (let n = minParts; n <= maxParts; n++) {
            const opt = document.createElement("option");
            opt.value = String(n);
            opt.textContent = n + (n === suggested ? " (suggéré)" : "");
            if (n === suggested) opt.selected = true;
            proposalPartsSelect.appendChild(opt);
        }

        if (data.ideal_parts && data.ideal_parts > maxParts) {
            proposalPartsHint.textContent =
                `Idéal : ${data.ideal_parts} parties — limité à ${maxParts} max.`;
        } else {
            proposalPartsHint.textContent = `De ${minParts} à ${maxParts} parties.`;
        }
    }

    function updateStats({ original, target, ratio, status, badgeClass, targetLabel }) {
        statsRow.hidden = false;
        statOriginal.textContent = original;
        statTarget.textContent = target;
        if (targetLabel && statTargetLabel) statTargetLabel.textContent = targetLabel;
        statRatio.textContent = ratio;
        statBadge.textContent = status;
        statBadge.className = "badge " + (badgeClass || "");
    }

    function addResultRow(jobId, name, original, final_, ratio, status, badgeClass) {
        if (document.querySelector(`tr[data-job-id="${jobId}"]`)) return;
        resultsCard.removeAttribute("hidden");
        const tr = document.createElement("tr");
        tr.dataset.jobId = jobId;
        tr.innerHTML = `
            <td>${escapeHtml(name)}</td>
            <td>${original}</td>
            <td>${final_}</td>
            <td>${ratio}</td>
            <td><span class="badge ${badgeClass}">${status}</span></td>
        `;
        resultsBody.prepend(tr);
    }

    function escapeHtml(str) {
        const div = document.createElement("div");
        div.textContent = str;
        return div.innerHTML;
    }

    function hideProposal() {
        pendingSplit = null;
        proposalCard.setAttribute("hidden", "");
    }

    function showProposal(data) {
        pendingSplit = data;
        if (data.upload_id) uploadId = data.upload_id;
        proposalCard.removeAttribute("hidden");
        proposalMessage.textContent =
            data.message ||
            "La compression seule ne suffit pas. Découpez le PDF en plusieurs parties compressées.";

        populatePartsSelect(data);
        const initialParts = data.suggested_parts || parseInt(proposalPartsSelect.value, 10);
        const plan = applySplitPlan(data, initialParts);
        pendingSplit.pages_per_part = plan.pagesPerPart;
        pendingSplit.chosen_parts = plan.parts;

        updateStats({
            original: data.original_size_mb + " Mo",
            target: data.target_size_mb + " Mo max",
            targetLabel: "Cible totale",
            ratio: data.compression_ratio + "%",
            status: "Découpe proposée",
            badgeClass: "badge-warning",
        });
    }

    proposalPartsSelect.addEventListener("change", () => {
        if (!pendingSplit) return;
        const parts = parseInt(proposalPartsSelect.value, 10);
        const plan = applySplitPlan(pendingSplit, parts);
        pendingSplit.pages_per_part = plan.pagesPerPart;
        pendingSplit.chosen_parts = plan.parts;
    });

    proposalCancel.addEventListener("click", () => {
        if (isProcessing) return;
        hideProposal();
    });

    proposalAccept.addEventListener("click", () => {
        if (!selectedFile || !pendingSplit || isProcessing) return;
        const parts = parseInt(proposalPartsSelect.value, 10);
        const plan = applySplitPlan(pendingSplit, parts);
        startProcessing({ acceptSplit: true, splitPages: plan.pagesPerPart });
    });

    proposalSingle.addEventListener("click", () => {
        if (!selectedFile || isProcessing) return;
        startProcessing({ forceSingle: true });
    });

    function stopPolling() {
        /* boucle unique — rien à arrêter */
    }

    async function pollUntilFinished(jobId) {
        while (true) {
            const response = await fetch("/api/jobs/" + jobId);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Erreur de suivi.");

            const jobPct = UPLOAD_WEIGHT + (data.progress || 0) * (100 - UPLOAD_WEIGHT) / 100;
            showProgress(jobPct, data.message || "Traitement…");

            if (data.status === "running") {
                await sleep(POLL_INTERVAL_MS);
                continue;
            }

            if (handledJobId === jobId) return;
            handledJobId = jobId;

            if (data.status === "suggest_split") {
                showProgress(100, "Découpe recommandée");
                setTimeout(() => hideProgress(), 600);
                showProposal(data);
                setLoading(false);
                isProcessing = false;
                return;
            }

            if (data.status === "error") {
                hideProgress();
                setLoading(false);
                isProcessing = false;
                uploadId = null;
                throw new Error(data.error || data.message);
            }

            if (data.status === "done") {
                showProgress(98, "Téléchargement…");
                const dlResponse = await fetch(data.download_url);
                if (!dlResponse.ok) throw new Error("Erreur lors du téléchargement.");

                const blob = await dlResponse.blob();
                const disposition = dlResponse.headers.get("Content-Disposition");
                let downloadName = "resultat.pdf";
                if (disposition) {
                    const match = disposition.match(/filename[^;=\n]*=(['"]?)([^'"\n]*)\1/);
                    if (match) downloadName = match[2];
                }

                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = downloadName;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                URL.revokeObjectURL(url);

                showProgress(100, "Terminé");
                hideProposal();
                uploadId = null;
                setTimeout(() => hideProgress(), 800);
                setLoading(false);
                isProcessing = false;

                const meta = data.metadata || {};
                const isZip = downloadName.endsWith(".zip");
                const status = meta.target_reached ? "Terminé" : "Partiel";
                const badgeClass = meta.target_reached ? "badge-success" : "badge-warning";

                let message = isZip
                    ? `ZIP téléchargé (${meta.parts_count || "?"} parties).`
                    : "PDF traité et téléchargé.";

                if (meta.original_size_mb && meta.final_size_mb) {
                    message = `${meta.original_size_mb} Mo → ${meta.final_size_mb} Mo`;
                    if (meta.compression_ratio > 0) message += ` (-${meta.compression_ratio}%)`;
                    if (isZip) message += ` — ${meta.parts_count} parties`;
                }

                updateStats({
                    original: meta.original_size_mb ? meta.original_size_mb + " Mo" : "—",
                    target: meta.final_size_mb ? meta.final_size_mb + " Mo" : "—",
                    targetLabel: "Résultat",
                    ratio: meta.compression_ratio ? meta.compression_ratio + "%" : "—",
                    status,
                    badgeClass,
                });

                addResultRow(
                    jobId,
                    selectedFile.name,
                    meta.original_size_mb ? meta.original_size_mb + " Mo" : "—",
                    meta.final_size_mb ? meta.final_size_mb + " Mo" : "—",
                    meta.compression_ratio ? meta.compression_ratio + "%" : "—",
                    status,
                    badgeClass
                );

                showSuccess(message);
                return;
            }

            throw new Error("Réponse inattendue du serveur.");
        }
    }

    function uploadFileXHR(file, options = {}) {
        const { silent = false } = options;
        return new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            const formData = new FormData();
            formData.append("file", file);

            xhr.upload.addEventListener("progress", (e) => {
                if (!e.lengthComputable) return;
                if (silent) {
                    const pct = Math.round((e.loaded / e.total) * 100);
                    showEstimatePending(`envoi ${pct}%…`);
                    return;
                }
                const uploadPct = (e.loaded / e.total) * UPLOAD_WEIGHT;
                const mb = (e.loaded / (1024 * 1024)).toFixed(0);
                const totalMb = (e.total / (1024 * 1024)).toFixed(0);
                showProgress(uploadPct, `Envoi ${mb}/${totalMb} Mo…`);
            });

            xhr.addEventListener("load", () => {
                try {
                    const data = JSON.parse(xhr.responseText);
                    if (xhr.status >= 200 && xhr.status < 300) {
                        resolve(data);
                    } else {
                        reject(new Error(data.error || "Erreur upload."));
                    }
                } catch {
                    reject(new Error("Erreur upload."));
                }
            });

            xhr.addEventListener("error", () => reject(new Error("Erreur réseau pendant l'envoi.")));
            xhr.open("POST", "/api/upload");
            xhr.send(formData);
        });
    }

    function startJobXHR(upload_id, options = {}) {
        const { acceptSplit = false, splitPages = null, forceSingle = false } = options;
        return new Promise((resolve, reject) => {
            const xhr = new XMLHttpRequest();
            const formData = new FormData();
            const targetMb = getTargetSizeMb() || 5;
            formData.append("upload_id", upload_id);
            formData.append("mode", acceptSplit ? "split_compress" : modeSelect.value);
            formData.append("target_size_mb", targetMb.toFixed(3));
            formData.append("pages_per_part", splitPages || pagesInput.value);
            if (acceptSplit) formData.append("accept_split", "true");
            if (forceSingle) formData.append("force_single", "true");

            xhr.addEventListener("load", () => {
                try {
                    const data = JSON.parse(xhr.responseText);
                    if (xhr.status >= 200 && xhr.status < 300) resolve(data);
                    else reject(new Error(data.error || "Erreur démarrage."));
                } catch {
                    reject(new Error("Erreur démarrage."));
                }
            });
            xhr.addEventListener("error", () => reject(new Error("Erreur réseau.")));
            xhr.open("POST", "/api/start");
            xhr.send(formData);
        });
    }

    async function ensureUpload() {
        if (uploadId) {
            return uploadId;
        }
        if (backgroundUploadPromise) {
            await backgroundUploadPromise;
            if (uploadId) return uploadId;
        }
        const up = await uploadFileXHR(selectedFile);
        uploadId = up.upload_id;
        showProgress(UPLOAD_WEIGHT, "Fichier reçu — traitement…");
        return uploadId;
    }

    async function startProcessing(options = {}) {
        const { acceptSplit = false, splitPages = null, forceSingle = false } = options;
        if (!selectedFile || isProcessing) return;

        isProcessing = true;
        handledJobId = null;
        hideAlerts();
        hideProposal();
        setLoading(true);
        showProgress(1, "Préparation…");

        try {
            const id = await ensureUpload();
            const start = await startJobXHR(id, { acceptSplit, splitPages, forceSingle });
            if (start.upload_id) uploadId = start.upload_id;

            await pollUntilFinished(start.job_id);
        } catch (err) {
            hideProgress();
            setLoading(false);
            isProcessing = false;
            uploadId = null;
            showError(err.message);
        }
    }

    form.addEventListener("submit", (e) => {
        e.preventDefault();
        startProcessing({});
    });

    updateModeFields();
    updateCompressionDisplay();
});
