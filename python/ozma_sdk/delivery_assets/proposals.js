(() => {
  "use strict";

  window.ozmaProposals = (container, options) => {
    const { principal, revision, version, value, onImport } = options || {};
    const root = document.createElement("section");
    const status = document.createElement("p");
    const download = document.createElement("button");
    const label = document.createElement("label");
    const input = document.createElement("input");

    download.type = "button";
    download.textContent = "Download proposal";
    label.textContent = "Import proposal file ";
    input.type = "file";
    input.accept = ".json,application/json";
    label.append(input);

    const say = (message) => {
      status.textContent = message;
    };
    download.addEventListener("click", () => {
      try {
        if (typeof value !== "function")
          throw new Error("Proposal value is unavailable");
        const proposedText = value();
        if (typeof proposedText !== "string")
          throw new Error("Proposal value must be text");
        const proposal = {
          schema: "org.ozma.notes.proposal/1",
          principal,
          revision,
          expected: version,
          value: proposedText,
        };
        const json = JSON.stringify(proposal);
        if (new TextEncoder().encode(json).byteLength > 60000)
          throw new Error("Proposal exceeds 60000 UTF-8 bytes");
        const url = URL.createObjectURL(
          new Blob([json], { type: "application/json" }),
        );
        const link = document.createElement("a");
        link.href = url;
        link.download = "ozma-proposal.json";
        link.click();
        URL.revokeObjectURL(url);
        say("Proposal downloaded.");
      } catch (error) {
        say(String((error && error.message) || error));
      }
    });

    input.addEventListener("change", async () => {
      const file = input.files && input.files[0];
      input.value = "";
      if (!file) return;
      try {
        if (file.size > 131072)
          throw new Error("Proposal file exceeds 131072 bytes");
        const text = await file.text();
        if (new TextEncoder().encode(text).byteLength > 131072)
          throw new Error("Proposal file exceeds 131072 UTF-8 bytes");
        const proposal = JSON.parse(text);
        if (
          !proposal ||
          typeof proposal !== "object" ||
          Array.isArray(proposal)
        )
          throw new Error("Invalid proposal object");
        const keys = Object.keys(proposal).sort();
        if (
          keys.length !== 5 ||
          keys.join(",") !== "expected,principal,revision,schema,value"
        )
          throw new Error("Unexpected proposal fields");
        if (proposal.schema !== "org.ozma.notes.proposal/1")
          throw new Error("Unsupported proposal schema");
        if (
          proposal.principal !== principal ||
          proposal.revision !== revision ||
          proposal.expected !== version
        )
          throw new Error(
            "Proposal principal, revision, or version does not match",
          );
        if (typeof proposal.value !== "string")
          throw new Error("Proposal value must be text");
        if (new TextEncoder().encode(proposal.value).byteLength > 60000)
          throw new Error("Proposal value exceeds 60000 UTF-8 bytes");
        if (typeof onImport !== "function")
          throw new Error("Proposal import is unavailable");
        if (
          !window.confirm(
            "Import this proposal? This will pass its text to the configured import handler.",
          )
        )
          return;
        onImport(proposal.value);
        say("Proposal imported.");
      } catch (error) {
        say(String((error && error.message) || error));
      }
    });

    root.append(download, label, status);
    if (container && typeof container.append === "function")
      container.append(root);
    return root;
  };
})();
