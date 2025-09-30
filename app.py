from flask import Flask, render_template, request, jsonify  # pyright: ignore[reportMissingImports]
import json
import os
import math
from difflib import SequenceMatcher

app = Flask(__name__)

# --- Load dataset ---
DATA_PATH = os.path.join(os.path.dirname(__file__), "reciepes.json")
with open(DATA_PATH, "r", encoding="utf-8") as f:
    RECIPES = json.load(f)

# Build ingredient index: set of canonical ingredient names
def canonicalize(name: str) -> str:
    name = name.lower().strip()
    # very simple normalization rules
    replacements = [
        ("granulated ", ""),
        ("powdered ", ""),
        ("ground ", ""),
        ("fresh ", ""),
        ("dried ", ""),
        ("chopped ", ""),
        ("sliced ", ""),
        ("large ", ""),
        ("small ", ""),
        ("cups", ""),
        ("cup", ""),
        ("tbsp", ""),
        ("tsp", ""),
    ]
    for a, b in replacements:
        name = name.replace(a, b)
    # remove plural simple s
    if name.endswith("es") and len(name) > 4:
        # e.g., tomatoes -> tomato
        if name[-3] in "aeiou":
            pass
    if name.endswith("s") and not name.endswith("ss"):
        name = name[:-1]
    name = name.strip()
    return name

# Precompute recipe canonical ingredient lists & popularity norm
def preprocess(recipes):
    max_pop = max((r.get("popularity", 0) for r in recipes), default=1)
    for r in recipes:
        r["_canon_ings"] = []
        for ing in r["ingredients"]:
            cname = canonicalize(ing["name"])
            r["_canon_ings"].append({"name": cname, "importance": ing.get("importance", 1.0)})
        r["_pop_norm"] = (r.get("popularity", 0) / max_pop) if max_pop else 0
preprocess(RECIPES)

# --- Simple substitution map (seed) ---
# Format: missing -> list of candidate substitutes ranked by suitability (desc)
SEED_SUBSTITUTES = {
    "butter": ["oil", "olive oil", "ghee"],
    "milk": ["water", "yogurt", "buttermilk"],
    "cheddar cheese": ["mozzarella", "paneer", "american cheese"],
    "olive oil": ["oil", "butter"],
    "sugar": ["honey", "jaggery"],
    "egg": ["banana (mashed)", "yogurt (for baking)"]
}

# Levenshtein-like similarity using SequenceMatcher
def word_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()

# Substitution suggester: combine seed map and fuzzy matching
def suggest_substitutes(missing_name, pantry_canon_set, top_k=3):
    missing = canonicalize(missing_name)
    candidates = []
    # direct seeded substitutes (highest priority)
    for s in SEED_SUBSTITUTES.get(missing, []):
        candidates.append((s, 0.9))
    # any pantry items with good fuzzy match
    for p in pantry_canon_set:
        sim = word_similarity(p, missing)
        if sim > 0.6:
            candidates.append((p, 0.5 + 0.4 * sim))  # boost by similarity
    # also fuzzy against known ingredient vocab in recipes
    all_known = set()
    for r in RECIPES:
        for ing in r["_canon_ings"]:
            all_known.add(ing["name"])
    for k in all_known:
        sim = word_similarity(k, missing)
        if sim > 0.75 and k not in pantry_canon_set:
            candidates.append((k, 0.45 + 0.45 * sim))
    # sort by score and unique
    ordered = []
    seen = set()
    for c, score in sorted(candidates, key=lambda x: -x[1]):
        if c not in seen:
            ordered.append({"ingredient": c, "score": round(score, 3), "in_pantry": c in pantry_canon_set})
            seen.add(c)
        if len(ordered) >= top_k:
            break
    return ordered

# --- Coverage scoring (greedy) ---
def score_recipe_for_pantry(recipe, pantry_canon_set):
    total_importance = sum(ing["importance"] for ing in recipe["_canon_ings"])
    avail_importance = sum(ing["importance"] for ing in recipe["_canon_ings"] if ing["name"] in pantry_canon_set)
    coverage = (avail_importance / total_importance) if total_importance > 0 else 0.0
    missing = [ing["name"] for ing in recipe["_canon_ings"] if ing["name"] not in pantry_canon_set]
    # simple scoring: coverage dominates, then pop, then negative missing ratio
    missing_ratio = len(missing) / max(1, len(recipe["_canon_ings"]))
    score = 0.55 * coverage + 0.25 * (1 - missing_ratio) + 0.20 * recipe["_pop_norm"]
    return {
        "recipe_id": recipe["id"],
        "title": recipe["title"],
        "ingredient_match_percentage": round(coverage * 100, 1),  # Convert to percentage
        "missing": missing,
        "missing_count": len(missing),
        "time_minutes": recipe.get("time_minutes"),
        "match_quality": round(score * 100, 1)  # Convert to percentage for better UX
    }

# --- Format substitution suggestions in human-friendly way ---
def format_substitution_message(substitutes_list):
    """Convert substitution list to human-friendly sentence."""
    if not substitutes_list:
        return "No suitable replacements found."
    
    # Get the best substitutes (limit to 2-3 for readability)
    good_subs = [s["ingredient"] for s in substitutes_list[:3] if s.get("score", 0) > 0.3]
    if not good_subs:
        return "No suitable replacements found."
    
    if len(good_subs) == 1:
        return f"Try using {good_subs[0]} instead."
    elif len(good_subs) == 2:
        return f"Try using {good_subs[0]} or {good_subs[1]} instead."
    else:
        return f"Try using {', '.join(good_subs[:-1])}, or {good_subs[-1]} instead."

def format_subs_used_example(subs_used):
    """Format the substitution example in human-friendly way."""
    if not subs_used:
        return "All ingredients available!"
    
    messages = []
    for sub in subs_used[:2]:  # Limit to 2 examples for clarity
        missing = sub["missing"]
        replacement = sub["substitute"]
        messages.append(f"replace {missing} with {replacement}")
    
    if len(messages) == 1:
        return f"You can {messages[0]}."
    else:
        return f"You can {' and '.join(messages)}."

# --- Backtracking: can we make recipe if we allow N substitutions? ---
def can_make_with_subs(recipe, pantry_canon_set, max_subs=1):
    # We attempt to match required ingredients; treat all ingredients as required for simplicity here.
    missing = [ing["name"] for ing in recipe["_canon_ings"] if ing["name"] not in pantry_canon_set]
    # Quick accept if nothing missing
    if not missing:
        return True, []
    # Try to cover missing items using substitutes from pantry
    subs_used = []
    for miss in missing:
        subs = suggest_substitutes(miss, pantry_canon_set, top_k=5)
        matched = False
        for s in subs:
            if s["in_pantry"]:
                matched = True
                subs_used.append({"missing": miss, "substitute": s["ingredient"]})
                break
        if not matched:
            # no direct pantry substitute for this missing ingredient
            pass
    if len(subs_used) <= max_subs and len(subs_used) >= len(missing):
        return True, subs_used
    # fallback: if the number of missing <= max_subs and pantry contains general items like oil/butter -> allow
    if len(missing) <= max_subs:
        # allow with generic substitutes if available
        fallback_subs = []
        for miss in missing:
            subs = suggest_substitutes(miss, pantry_canon_set, top_k=3)
            if subs:
                fallback_subs.append({"missing": miss, "substitute": subs[0]["ingredient"]})
        if len(fallback_subs) >= len(missing):
            return True, fallback_subs
    return False, subs_used

# --- API endpoint: /api/suggest ---
@app.route("/api/suggest", methods=["POST"])
def api_suggest():
    data = request.json or {}
    raw_ings = data.get("ingredients", "")
    top_k = int(data.get("top_k", 8))
    allow_subs = bool(data.get("allow_subs", True))
    max_subs = int(data.get("max_subs", 1))

    # normalize pantry (split by commas/newlines/spaces)
    if isinstance(raw_ings, str):
        tokens = [t.strip() for t in raw_ings.replace("\n", ",").split(",") if t.strip()]
    elif isinstance(raw_ings, list):
        tokens = raw_ings
    else:
        tokens = []

    pantry_canon = set(canonicalize(t) for t in tokens if t)
    # also include single-word tokens splitted by space if user typed space separated
    extra = set()
    for t in tokens:
        parts = t.split()
        for p in parts:
            if len(p) > 2:
                extra.add(canonicalize(p))
    pantry_canon |= extra

    # Score all recipes quickly (greedy coverage)
    metas = []
    for r in RECIPES:
        s = score_recipe_for_pantry(r, pantry_canon)
        metas.append((s, r))
    # sort by match_quality desc
    metas.sort(key=lambda x: -x[0]["match_quality"])
    results = []
    for s_meta, r in metas[: top_k * 2]:
        # For each top candidate, compute substitutes for missing items
        missing = s_meta["missing"]
        subs = {}
        suggested_replacements = {}  # Human-friendly version
        for m in missing:
            sub_list = suggest_substitutes(m, pantry_canon, top_k=3)
            subs[m] = sub_list  # Keep original for any legacy needs
            suggested_replacements[m] = format_substitution_message(sub_list)
        # check backtracking/exact possibility
        can_make, subs_used = (False, [])
        if not missing:
            can_make, subs_used = True, []
        elif allow_subs:
            can_make, subs_used = can_make_with_subs(r, pantry_canon, max_subs=max_subs)
        
        results.append({
            "recipe_id": s_meta["recipe_id"],
            "title": s_meta["title"],
            "ingredient_match_percentage": s_meta["ingredient_match_percentage"],
            "missing": missing,
            "missing_count": s_meta["missing_count"],
            "time_minutes": s_meta.get("time_minutes"),
            "match_quality": s_meta["match_quality"],
            "suggested_replacements": suggested_replacements,
            "can_make_with_subs": can_make,
            "substitution_example": format_subs_used_example(subs_used)
        })
    # final trim and return top_k
    return jsonify({"pantry": list(pantry_canon), "results": results[:top_k]})

# --- API endpoint: /api/ingredients for autocomplete ---
@app.route("/api/ingredients", methods=["GET"])
def api_ingredients():
    """Get all unique ingredients from recipes for autocomplete."""
    ingredients_set = set()
    
    # Extract all ingredient names from recipes
    for recipe in RECIPES:
        for ingredient in recipe["ingredients"]:
            # Add both original and canonicalized versions
            original_name = ingredient["name"].lower().strip()
            canon_name = canonicalize(ingredient["name"])
            ingredients_set.add(original_name)
            if canon_name != original_name:
                ingredients_set.add(canon_name)
    
    # Convert to sorted list for better UX
    ingredients_list = sorted(list(ingredients_set))
    return jsonify({"ingredients": ingredients_list})

# --- Frontend route ---
@app.route("/")
def index():
    return render_template("index.html")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
