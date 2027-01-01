document.querySelectorAll(".report-problem-btn").forEach(button => {
  button.addEventListener("click", async () => {
    if (!confirm("This freezes the order until it has been looked into. Continue?")) return;

    const res = await fetch(`/api/report-problem/${button.dataset.id}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content
      },
      body: JSON.stringify({ reason: button.dataset.reason })
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      alert(data.message || "Something went wrong.");
    }
    window.location.reload();
  });
});
