//
// Language switcher for predicate labels
//
document.addEventListener("DOMContentLoaded", () => {
  const langSpanContainers = new Set(Array.from(document.querySelectorAll("span[lang]")).map(span => span.parentElement));

  function switchToLanguage(targetLang) {
    for (container of langSpanContainers) {
      const spans = Array.from(container.querySelectorAll("span"));

      const tryToShowSpansWith = (targetLang) => {
        const matchingSpans = spans.filter(span => span.getAttribute("lang") === targetLang);
        if (matchingSpans.length > 0) {
          matchingSpans.forEach(span => span.style.display = "initial");
          spans.filter(span => span.getAttribute("lang") != targetLang).forEach(span => span.style.display = "none");
          return true;
        } else {
          return false;
        }
      };

      if (targetLang == "all") {
        spans.forEach(span => span.style.display = "initial");
        continue;
      }

      // show spans with matching lang tag
      if (tryToShowSpansWith(targetLang))
        continue;
      // if empty: show spans with lang "en"
      if (tryToShowSpansWith("en"))
        continue;
      // if empty: show spans without lang attribute
      if (tryToShowSpansWith(null))
        continue;

      // if empty: show all spans
      spans.forEach(span => span.style.display = "initial");
    }

    localStorage.setItem("language", targetLang);
  }

  // Create language switcher links
  const allLangs = new Set(Array.from(document.querySelectorAll("span[lang]")).map(span => span.getAttribute("lang")))
  for (let lang of Array.from(allLangs).sort()) {
    const a = document.createElement("a");
    a.setAttribute("href", "#");
    a.setAttribute("lang", lang);
    a.textContent = lang;

    a.addEventListener("click", event => {
      switchToLanguage(lang);
      event.preventDefault();
    });

    document.querySelector("nav div.lang_selector > div").append(a);
  }

  const a = document.createElement("a");
  a.setAttribute("href", "#");
  a.textContent = "all";

  a.addEventListener("click", event => {
    switchToLanguage("all");
    event.preventDefault();
  });

  document.querySelector("nav div.lang_selector > div").append(a);

  // Switch to stored language
  if (localStorage.getItem("language"))
    switchToLanguage(localStorage.getItem("language"));
});


document.addEventListener("DOMContentLoaded", () => {
  let graphs = new Set(Array.from(document.querySelectorAll("h2.graph > a > span")).map(span => span));

  let graph_preference = localStorage.getItem("graph_preference");
  if (!graph_preference) {
    localStorage.setItem("graph_preference", []);
    graph_preference = {};
  } else {
    graph_preference = JSON.parse(graph_preference);
  }

  // create graph menu and update graph_preference
  for (const graph of graphs) {
    if (!(graph.textContent in graph_preference)) {
      if (nsfw_graphs.includes(graph.textContent)) {
        graph_preference[graph.textContent] = false;
      } else {
        graph_preference[graph.textContent] = true;
      }
    }

    if (!graph_preference[graph.textContent]) {
      graph.closest("div").querySelector("table").style["display"] = "none";
      const a_graph = graph.closest("div").querySelector("a.graph_toggle");
      a_graph.textContent = "show";
      a_graph.classList.add("hide");
    } else {
      graph.closest("div").querySelector("a.graph_toggle").textContent = "hide";
    }
  }

  const a_graphs = Array.from(document.querySelectorAll("a.graph_toggle"));
  a_graphs.map(a => a.addEventListener("click", event => {
    const graph = event.target.closest("div").querySelector("h2 a:nth-of-type(1)").textContent.trim();
    const a_hide = event.target.classList.toggle("hide");
    if (a_hide) {
      event.target.closest("div").querySelector("table").style["display"] = "none";
      event.target.textContent = "show";
      graph_preference[graph] = false;
    } else {
      event.target.closest("div").querySelector("table").style["display"] = "table";
      event.target.textContent = "hide";
      graph_preference[graph] = true;
    }
    localStorage.setItem("graph_preference", JSON.stringify(graph_preference));
    event.preventDefault();
  }))
});


// Select the theme toggle button
const themeToggleButton = document.getElementById('theme-toggle');

// Check if there's a saved theme in localStorage
const savedTheme = localStorage.getItem('theme');

// Apply the saved theme if it exists
if (savedTheme) {
    document.body.classList.add(savedTheme);
    // Change the icon based on the theme
    themeToggleButton.textContent = savedTheme === 'dark-theme' ? '🌞' : '🌙';
} else {
    // Default to light theme
    document.body.classList.add('light-theme');
    themeToggleButton.textContent = '🌙';
}

// Toggle theme on button click
themeToggleButton.addEventListener('click', () => {
    const currentTheme = document.body.classList.contains('light-theme') ? 'light-theme' : 'dark-theme';
    const newTheme = currentTheme === 'light-theme' ? 'dark-theme' : 'light-theme';

    // Toggle classes
    document.body.classList.remove(currentTheme);
    document.body.classList.add(newTheme);

    // Save the new theme to localStorage
    localStorage.setItem('theme', newTheme);

    // Change the icon based on the theme
    themeToggleButton.textContent = newTheme === 'dark-theme' ? '🌞' : '🌙';
});

// Select the search form and search input
const searchForm = document.getElementById('search-form');
const searchInput = document.getElementById('search');

// Handle Enter key press in the search input field
searchInput.addEventListener('keydown', function (event) {
    if (event.key === 'Enter') {
        searchForm.submit(); // Submit the form if Enter is pressed
    }
});

// Handle search button click
const searchButton = searchForm.querySelector('button');
searchButton.addEventListener('click', function (event) {
    // Prevent default button action, as it's inside a form
    event.preventDefault();
    searchForm.submit(); // Submit the form when the search button is clicked
});
