// Global variables for autocomplete
let allIngredients = [];
let currentHighlight = -1;

// Load ingredients when page loads
async function loadIngredients() {
  try {
    const response = await fetch("/api/ingredients");
    const data = await response.json();
    allIngredients = data.ingredients || [];
  } catch (error) {
    console.error("Error loading ingredients:", error);
  }
}

// Autocomplete functionality
function setupAutocomplete() {
  const ingredientsTextarea = document.getElementById("ingredients");
  const dropdown = document.getElementById("autocomplete-dropdown");

  ingredientsTextarea.addEventListener("input", handleInput);
  ingredientsTextarea.addEventListener("keydown", handleKeydown);
  document.addEventListener("click", handleDocumentClick);

  function handleInput(e) {
    const value = e.target.value;
    const cursorPos = e.target.selectionStart;
    
    // Find the current word being typed
    const beforeCursor = value.substring(0, cursorPos);
    const afterCursor = value.substring(cursorPos);
    
    // Find the start of the current ingredient (after last comma or start)
    const lastCommaIndex = beforeCursor.lastIndexOf(",");
    const currentIngredient = beforeCursor.substring(lastCommaIndex + 1).trim();
    
    if (currentIngredient.length < 2) {
      hideDropdown();
      return;
    }

    // Filter ingredients that match the current input
    const matches = allIngredients.filter(ingredient => 
      ingredient.toLowerCase().includes(currentIngredient.toLowerCase()) &&
      ingredient.toLowerCase() !== currentIngredient.toLowerCase()
    ).slice(0, 8); // Limit to 8 suggestions

    if (matches.length > 0) {
      showSuggestions(matches);
    } else {
      hideDropdown();
    }
  }

  function handleKeydown(e) {
    const dropdown = document.getElementById("autocomplete-dropdown");
    const items = dropdown.querySelectorAll(".autocomplete-item");

    if (dropdown.style.display === "none" || items.length === 0) return;

    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        currentHighlight = Math.min(currentHighlight + 1, items.length - 1);
        updateHighlight(items);
        break;
      case "ArrowUp":
        e.preventDefault();
        currentHighlight = Math.max(currentHighlight - 1, -1);
        updateHighlight(items);
        break;
      case "Enter":
        if (currentHighlight >= 0 && currentHighlight < items.length) {
          e.preventDefault();
          selectIngredient(items[currentHighlight].textContent);
        }
        break;
      case "Escape":
        hideDropdown();
        break;
    }
  }

  function handleDocumentClick(e) {
    if (!e.target.closest(".autocomplete-container")) {
      hideDropdown();
    }
  }

  function showSuggestions(matches) {
    const dropdown = document.getElementById("autocomplete-dropdown");
    dropdown.innerHTML = "";
    currentHighlight = -1;

    matches.forEach((ingredient, index) => {
      const item = document.createElement("div");
      item.className = "autocomplete-item";
      item.textContent = ingredient;
      item.addEventListener("click", () => selectIngredient(ingredient));
      dropdown.appendChild(item);
    });

    dropdown.style.display = "block";
  }

  function hideDropdown() {
    const dropdown = document.getElementById("autocomplete-dropdown");
    dropdown.style.display = "none";
    currentHighlight = -1;
  }

  function updateHighlight(items) {
    items.forEach((item, index) => {
      item.classList.toggle("highlighted", index === currentHighlight);
    });
  }

  function selectIngredient(ingredient) {
    const textarea = document.getElementById("ingredients");
    const value = textarea.value;
    const cursorPos = textarea.selectionStart;
    
    // Find the current word being typed
    const beforeCursor = value.substring(0, cursorPos);
    const afterCursor = value.substring(cursorPos);
    
    // Find the start of the current ingredient
    const lastCommaIndex = beforeCursor.lastIndexOf(",");
    const beforeCurrentWord = beforeCursor.substring(0, lastCommaIndex + 1);
    const padding = lastCommaIndex >= 0 ? " " : "";
    
    // Replace current word with selected ingredient
    const newValue = beforeCurrentWord + padding + ingredient + ", " + afterCursor.trim();
    textarea.value = newValue;
    
    // Position cursor after the inserted ingredient
    const newCursorPos = (beforeCurrentWord + padding + ingredient + ", ").length;
    textarea.setSelectionRange(newCursorPos, newCursorPos);
    
    hideDropdown();
    textarea.focus();
  }
}

// Initialize when page loads
document.addEventListener("DOMContentLoaded", () => {
  loadIngredients();
  setupAutocomplete();
});

document.getElementById("findBtn").addEventListener("click", async () => {
    const ing = document.getElementById("ingredients").value;
    const allow_subs = document.getElementById("allow_subs").checked;
    const max_subs = parseInt(document.getElementById("max_subs").value || "1");
  
    const resp = await fetch("/api/suggest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ingredients: ing, allow_subs: allow_subs, max_subs: max_subs, top_k: 8 })
    });
    const data = await resp.json();
    renderResults(data);
  });
  
  function renderResults(data) {
    const root = document.getElementById("results");
    root.innerHTML = "";
    const pantry = data.pantry || [];
    const header = document.createElement("div");
    header.className = "panel";
    header.innerHTML = `<strong>Pantry (canonicalized):</strong> ${pantry.join(", ")}`;
    root.appendChild(header);
  
    (data.results || []).forEach(res => {
      const card = document.createElement("div");
      card.className = "card";
      const title = document.createElement("h3");
      title.textContent = `${res.title} — Match Quality ${res.match_quality}% — Ingredient Match ${res.ingredient_match_percentage}%`;
      card.appendChild(title);
  
      const info = document.createElement("div");
      info.innerHTML = `<em>Time:</em> ${res.time_minutes || "-"} min &nbsp; | &nbsp; <em>Missing:</em> ${res.missing_count}`;
      card.appendChild(info);
  
      if (res.missing && res.missing.length > 0) {
        const missList = document.createElement("div");
        missList.innerHTML = "<strong>You're missing:</strong>";
        const ul = document.createElement("ul");
        res.missing.forEach(m => {
          const li = document.createElement("li");
          const suggestion = res.suggested_replacements && res.suggested_replacements[m] ? res.suggested_replacements[m] : "No suitable replacements found.";
          li.innerHTML = `<span class="miss">${m}</span> — <em>Suggested replacements:</em> ${suggestion}`;
          ul.appendChild(li);
        });
        missList.appendChild(ul);
        card.appendChild(missList);
      } else {
        const ok = document.createElement("div");
        ok.innerHTML = `<strong>Ready to make!</strong>`;
        card.appendChild(ok);
      }
  
      if (res.can_make_with_subs) {
        const note = document.createElement("div");
        note.className = "hint";
        note.innerHTML = `<strong>💡 Good news:</strong> ${res.substitution_example || "This recipe can be made with available substitutions!"}`;
        card.appendChild(note);
      }
  
      root.appendChild(card);
    });
  
    if ((data.results || []).length === 0) {
      root.innerHTML += "<div class='panel'>No suggestions found.</div>";
    }
  }
  