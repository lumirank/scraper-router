// Docs side nav: 1 list for every docs page. Edit the links here only.
(function () {
  "use strict";

  // Links: [page, section id, label, HTTP method]. A group with `fold` can close.
  var GROUPS = [
    {
      title: "Getting started",
      links: [
        ["index", "", "Introduction"],
        ["index", "when", "When to use it"],
        ["index", "concepts", "Core ideas"],
        ["index", "routing", "How a request is routed"],
        ["index", "quickstart", "Quickstart"],
      ],
    },
    {
      title: "Installation",
      fold: "installation",
      links: [
        ["installation", "requirements", "Requirements"],
        ["installation", "installer", "Run the installer"],
        ["installation", "options", "Installer options"],
        ["installation", "first-steps", "First steps"],
        ["installation", "workers", "Add a worker"],
        ["installation", "settings", "Server settings"],
        ["installation", "update", "Update and uninstall"],
      ],
    },
    {
      title: "API basics",
      fold: "api-basics",
      links: [
        ["api", "overview", "Overview"],
        ["api", "auth", "Authentication"],
        ["api", "conventions", "Conventions"],
        ["api", "providers", "Providers"],
        ["api", "replies", "Replies"],
        ["api", "cache", "Cache"],
        ["api", "proxies", "Proxies"],
        ["api", "page", "Page object"],
      ],
    },
    {
      title: "Endpoints",
      fold: "endpoints",
      links: [
        ["api", "scrape", "Scrape", "post"],
        ["api", "map", "Map", "post"],
        ["api", "search", "Search", "post"],
        ["api", "crawl", "Start a crawl", "post"],
        ["api", "crawl-status", "Crawl status", "get"],
        ["api", "crawl-cancel", "Cancel a crawl", "delete"],
        ["api", "client-me", "Check a key", "get"],
        ["api", "health", "Health", "get"],
      ],
    },
    {
      title: "API guides",
      fold: "api-guides",
      links: [
        ["api", "errors", "Errors"],
        ["api", "routing", "Routing and failover"],
        ["api", "timeouts", "Timeouts and retries"],
        ["api", "tools", "Swagger and Postman"],
      ],
    },
  ];
  var FILES = { index: "./", installation: "installation.html", api: "api.html" };
  var METHODS = { post: "POST", get: "GET", delete: "DEL" };

  var aside = document.querySelector(".sidebar[data-page]");
  if (!aside) return;
  var page = aside.getAttribute("data-page");

  function readSaved(key) {
    try {
      return localStorage.getItem(key);
    } catch (e) {
      return null;
    }
  }

  function save(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch (e) {}
  }

  function buildLink(item) {
    var a = document.createElement("a");
    var onPage = item[0] === page;
    a.href = (onPage && item[1] ? "" : FILES[item[0]]) + (item[1] ? "#" + item[1] : "");
    // site.js highlights only links to the open page
    if (onPage) a.setAttribute("data-section", item[1]);
    if (item[3]) {
      var tag = document.createElement("span");
      tag.className = "method method--" + item[3];
      tag.textContent = METHODS[item[3]];
      a.appendChild(tag);
    }
    a.appendChild(document.createTextNode(item[2]));
    return a;
  }

  aside.textContent = "";
  GROUPS.forEach(function (group) {
    var box = document.createElement(group.fold ? "details" : "div");
    var title = document.createElement(group.fold ? "summary" : "p");
    box.className = "sidebar__group";
    title.className = "sidebar__title";
    title.textContent = group.title;
    box.appendChild(title);
    group.links.forEach(function (item) {
      box.appendChild(buildLink(item));
    });
    if (group.fold) {
      // The reader's choice, else open for the open page's groups
      var key = "sr-nav-" + group.fold;
      var saved = readSaved(key);
      box.open = saved ? saved === "open" : group.links[0][0] === page;
      title.addEventListener("click", function () {
        // The click runs before the browser flips `open`
        save(key, box.open ? "closed" : "open");
      });
    }
    aside.appendChild(box);
  });

  // Opens the group of the section in the address, or the page's first group;
  // this wins over the reader's choice
  function openTarget() {
    var links = aside.querySelectorAll("a[data-section]");
    var id = location.hash.slice(1) || links[0].getAttribute("data-section");
    links.forEach(function (a) {
      var box = a.closest("details");
      if (box && a.getAttribute("data-section") === id) box.open = true;
    });
  }
  window.addEventListener("hashchange", openTarget);
  openTarget();
})();
