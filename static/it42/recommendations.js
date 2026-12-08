// Wait for the signed-in applicant's background match and replace the current page’s results fragment.
(async function () {
  const section = document.getElementById("recommendations");
  for (let attempt = 0; attempt < 40; attempt++) {
    await new Promise(resolve => setTimeout(resolve, Math.min(1000 * (attempt + 1), 5000)));
    try {
      const response = await fetch(section.dataset.url, { redirect: "error", cache: "no-store" });
      if (!response.ok) return;
      if (response.headers.get("X-Match-Pending") === "0") {
        section.innerHTML = await response.text();
        return;
      }
    } catch {
      return;
    }
  }
})();
