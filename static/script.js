document.addEventListener('DOMContentLoaded', () => {
    const chatForm = document.getElementById('chatForm');
    const messageInput = document.getElementById('messageInput');
    const sendButton = document.getElementById('sendButton');
    const chatBox = document.getElementById('chatBox');
    const loaderContainer = document.getElementById('loaderContainer');

    const pdfForm = document.getElementById('pdfForm');
    const pdfResult = document.getElementById('pdfResult');
    const uploadBtn = document.getElementById('uploadBtn');
    const pdfFileInput = document.getElementById('pdfFile');

    const questionInput = document.getElementById('pdfQuestion');
    const askBtn = document.getElementById('askPDFBtn');
    const answerDiv = document.getElementById('pdfAnswer');

    let currentDocId = null;

    const sessionId = "web-user-123";
    const websocket = new WebSocket(`ws://localhost:8000/ws?session_id=${sessionId}`);

    websocket.onmessage = (event) => {
        const botMessage = event.data;
        hideLoader();
        appendMessage(botMessage, 'bot-message', '🤖');
        enableInput();
    };
    websocket.onclose = () => {
        appendMessage("Chat session ended.", 'bot-message', '⚠️');
        disableInput();
    };
    websocket.onerror = () => {
        appendMessage("WebSocket error occurred.", 'bot-message', '❌');
        disableInput();
    };

    chatForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const message = messageInput.value.trim();
        if (!message) return;
        appendMessage(message, 'user-message', '😀');
        websocket.send(message);
        messageInput.value = '';
        showLoader();
        disableInput();
    });

    pdfForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        if (!pdfFileInput.files.length) {
            pdfResult.textContent = "Please select a PDF.";
            return;
        }

        uploadBtn.disabled = true;
        pdfResult.textContent = "Uploading and indexing...";
        answerDiv.textContent = "";
        const formData = new FormData(pdfForm);
        if (!pdfForm.use_ocr.checked) {
            formData.delete("use_ocr");
        } else {
            formData.set("use_ocr", "true");
        }

        try {
            const resp = await fetch('/upload-pdf', { method: 'POST', body: formData });
            const json = await resp.json();
            if (json.doc_id) {
                currentDocId = json.doc_id;
                pdfResult.innerHTML = `
                  ✅ Indexed. Document ID: <strong>${currentDocId}</strong>. You can now ask questions below.
                `;
            } else {
                pdfResult.textContent = "Upload failed: " + (json.error || "unknown");
            }
        } catch (err) {
            pdfResult.textContent = "Upload error.";
            console.error(err);
        } finally {
            uploadBtn.disabled = false;
        }
    });

    askBtn.addEventListener('click', async () => {
        const question = questionInput.value.trim();
        if (!question) return;
        if (!currentDocId) {
            answerDiv.textContent = "Upload and index a PDF first.";
            return;
        }
        answerDiv.textContent = "Fetching answer...";
        try {
            const resp = await fetch('/query-pdf', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ doc_id: currentDocId, question })
            });
            const json = await resp.json();
            if (json.answer) {
                answerDiv.textContent = json.answer;
            } else {
                answerDiv.textContent = "Error: " + (json.error || "No answer returned");
            }
        } catch (e) {
            answerDiv.textContent = "Request failed.";
        }
    });

    function appendMessage(text, type, avatarChar) {
        const messageDiv = document.createElement('div');
        messageDiv.classList.add('message', type);

        const avatarSpan = document.createElement('span');
        avatarSpan.classList.add('avatar', type === 'user-message' ? 'user-avatar' : 'bot-avatar');
        avatarSpan.textContent = avatarChar;

        const contentDiv = document.createElement('div');
        contentDiv.classList.add('message-content');
        contentDiv.textContent = text;

        if (type === 'user-message') {
            messageDiv.appendChild(contentDiv);
            messageDiv.appendChild(avatarSpan);
        } else {
            messageDiv.appendChild(avatarSpan);
            messageDiv.appendChild(contentDiv);
        }

        chatBox.appendChild(messageDiv);
        chatBox.scrollTop = chatBox.scrollHeight;
    }

    function showLoader() { loaderContainer.style.display = 'flex'; }
    function hideLoader() { loaderContainer.style.display = 'none'; }
    function disableInput() { messageInput.disabled = true; sendButton.disabled = true; }
    function enableInput() { messageInput.disabled = false; sendButton.disabled = false; messageInput.focus(); }
});
