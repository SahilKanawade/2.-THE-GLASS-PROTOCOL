
"use strict";

const TOTAL_LAYERS = 4;
const API_PROGRESS = "/api/progress";
const API_VERIFY = "/api/verify";

let verificationInProgress = false;

function setProgress(completed) {
    const progress = document.getElementById("progress");

    if (progress) {
        progress.textContent = `Completed: ${completed} / ${TOTAL_LAYERS}`;
    }
}

function showResult(layer, message, type) {
    const result = document.getElementById(`result-${layer}`);

    if (!result) return;

    result.textContent = message;
    result.className = `result ${type || ""}`.trim();
}

function showFlag(flag) {
    const flagBox = document.getElementById("flagbox");
    const flagElement = document.getElementById("flag");

    if (!flagBox || !flagElement || typeof flag !== "string") {
        return;
    }

    flagElement.textContent = flag;
    flagBox.hidden = false;

    flagBox.scrollIntoView({
        behavior: "smooth",
        block: "center"
    });
}

function activateTab(target) {
    const selectedPanel = document.getElementById(target);

    if (!selectedPanel) return;

    document.querySelectorAll(".tab").forEach(tab => {
        const active = tab.dataset.target === target;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-selected", String(active));
    });

    document.querySelectorAll(".panel").forEach(panel => {
        panel.classList.toggle("active", panel.id === target);
    });
}

document.querySelectorAll(".tab").forEach(button => {
    button.addEventListener("click", () => {
        activateTab(button.dataset.target);
    });
});

async function loadProgress() {
    try {
        const response = await fetch(API_PROGRESS, {
            method: "GET",
            headers: {
                "Accept": "application/json"
            },
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("Progress request failed.");
        }

        const data = await response.json();

        if (!Array.isArray(data.completed)) {
            throw new Error("Invalid progress response.");
        }

        const validLayers = [
            "layer1",
            "layer2",
            "layer3",
            "layer4"
        ];

        const completed = data.completed.filter(
            layer => validLayers.includes(layer)
        );

        setProgress(completed.length);

        completed.forEach(layer => {
            const input = document.getElementById(layer);
            const button = input?.parentElement?.querySelector("button");

            if (input) {
                input.disabled = true;
                input.placeholder = "Investigation completed";
            }

            if (button) {
                button.disabled = true;
                button.textContent = "COMPLETED";
            }

            showResult(
                layer,
                "This investigation stage was previously verified.",
                "good"
            );
        });

        if (completed.length === TOTAL_LAYERS) {
            const finalResult = document.getElementById("result-layer4");

            if (finalResult) {
                finalResult.textContent =
                    "All investigation stages have been completed.";
            }

            if (data.flag) {
                showFlag(data.flag);
            }
        }

    } catch (error) {
        console.error("Progress loading error:", error);

        const progress = document.getElementById("progress");

        if (progress) {
            progress.textContent = "Progress service unavailable.";
        }
    }
}

async function verify(layer) {
    if (verificationInProgress) return;

    const validLayers = [
        "layer1",
        "layer2",
        "layer3",
        "layer4"
    ];

    if (!validLayers.includes(layer)) {
        return;
    }

    const input = document.getElementById(layer);
    const result = document.getElementById(`result-${layer}`);
    const button = input?.parentElement?.querySelector("button");

    if (!input || !result || !button) {
        console.error("Validation elements are missing:", layer);
        return;
    }

    const answer = input.value.trim();

    if (!answer) {
        showResult(
            layer,
            "Enter your investigation conclusion.",
            "bad"
        );
        input.focus();
        return;
    }

    if (answer.length > 150) {
        showResult(
            layer,
            "The submitted answer exceeds the allowed length.",
            "bad"
        );
        return;
    }

    verificationInProgress = true;
    button.disabled = true;
    input.disabled = true;

    result.textContent = "Checking evidence...";
    result.className = "result";

    try {
        const response = await fetch(API_VERIFY, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            body: JSON.stringify({
                layer: layer,
                answer: answer
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.message || "Validation request failed."
            );
        }

        if (data.ok) {
            showResult(layer, data.message, "good");

            input.disabled = true;
            input.placeholder = "Investigation completed";

            button.textContent = "COMPLETED";
            button.disabled = true;

            if (typeof data.completed === "number") {
                setProgress(data.completed);
            }

            if (data.flag) {
                showFlag(data.flag);
            }

        } else {
            showResult(
                layer,
                data.message || "Evidence does not support that conclusion.",
                "bad"
            );

            input.disabled = false;
            button.disabled = false;
            input.focus();
        }

    } catch (error) {
        console.error("Validation error:", error);

        showResult(
            layer,
            "Validation service unavailable. Please try again.",
            "bad"
        );

        input.disabled = false;
        button.disabled = false;

    } finally {
        verificationInProgress = false;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const firstTab = document.querySelector(".tab");

    if (firstTab) {
        activateTab(firstTab.dataset.target);
    }

    loadProgress();
});
