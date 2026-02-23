function startProgressStream(taskId) {
    const evtSource = new EventSource("/task/" + taskId + "/stream");
    const progressBar = document.getElementById("progress-bar");
    const statusText = document.getElementById("status-text");
    const actionsDiv = document.getElementById("actions");

    evtSource.onmessage = function(event) {
        const data = JSON.parse(event.data);

        if (data.type === "progress") {
            if (data.total > 0) {
                progressBar.max = data.total;
                progressBar.value = data.completed;
            }
            statusText.textContent = data.message + " (" + data.completed + "/" + data.total + ")";
        } else if (data.type === "complete") {
            progressBar.value = progressBar.max;
            statusText.textContent = "Translation complete!";
            actionsDiv.innerHTML = '<a href="' + data.download_url + '" role="button">Download Markdown</a>';
            evtSource.close();
        } else if (data.type === "error") {
            statusText.textContent = "Error: " + data.message;
            actionsDiv.innerHTML =
                '<form action="/task/' + taskId + '/resume" method="post" style="display:inline">' +
                '<button type="submit" class="secondary">Resume</button></form>';
            evtSource.close();
        } else if (data.type === "cancelled") {
            statusText.textContent = "Task cancelled. Click Resume to continue.";
            actionsDiv.innerHTML =
                '<form action="/task/' + taskId + '/resume" method="post" style="display:inline">' +
                '<button type="submit" class="secondary">Resume</button></form>';
            evtSource.close();
        }
    };

    evtSource.onerror = function() {
        evtSource.close();
        // Reload page to show current state
        setTimeout(function() { location.reload(); }, 2000);
    };
}
