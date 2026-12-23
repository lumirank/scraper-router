// Scraper Router site: theme, code tabs, copy, highlight, nav, table of contents.
(function () {
  "use strict";

  var COPY_ICON =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>';
  var DONE_ICON =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';

  // Theme

  function setTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("sr-theme", theme);
    } catch (e) {}
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var now = document.documentElement.getAttribute("data-theme");
      setTheme(now === "dark" ? "light" : "dark");
    });
  });

  // Mobile menu

  document.querySelectorAll("[data-menu-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.body.classList.toggle("nav-open");
    });
  });

  document.addEventListener("click", function (ev) {
    if (!document.body.classList.contains("nav-open")) return;
    var link = ev.target.closest(".sidebar a, .mobile-nav a");
    if (link) document.body.classList.remove("nav-open");
  });

  // Syntax highlight

  function esc(s) {
    return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  var RULES = {
    json: [
      ["tok-key", /"(?:\\.|[^"\\])*"(?=\s*:)/y],
      ["tok-str", /"(?:\\.|[^"\\])*"/y],
      ["tok-num", /-?\b\d+(?:\.\d+)?\b/y],
      ["tok-kw", /\b(?:true|false|null)\b/y],
    ],
    bash: [
      ["tok-com", /#[^\n]*/y],
      ["tok-str", /'[^']*'|"(?:\\.|[^"\\])*"/y],
      ["tok-flag", /(?<=\s)--?[A-Za-z][\w-]*/y],
      ["tok-key", /\$\{?[A-Za-z_]\w*\}?/y],
      ["tok-kw", /\b(?:curl|cd|git|sudo|docker|bash|make|export)\b/y],
    ],
    python: [
      ["tok-com", /#[^\n]*/y],
      ["tok-str", /[fbr]?("""[\s\S]*?"""|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/y],
      [
        "tok-kw",
        /\b(?:import|from|as|def|return|if|elif|else|while|for|in|not|and|or|print|True|False|None|with|break|raise|try|except)\b/y,
      ],
      ["tok-num", /\b\d+(?:\.\d+)?\b/y],
    ],
    js: [
      ["tok-com", /\/\/[^\n]*/y],
      ["tok-str", /`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/y],
      [
        "tok-kw",
        /\b(?:const|let|var|await|async|function|return|if|else|while|for|of|new|true|false|null|throw|break)\b/y,
      ],
      ["tok-num", /\b\d+(?:\.\d+)?\b/y],
    ],
  };

  function highlight(text, lang) {
    var rules = RULES[lang];
    if (!rules) return esc(text);
    var out = "";
    var plain = "";
    var i = 0;
    while (i < text.length) {
      var hit = null;
      for (var r = 0; r < rules.length; r++) {
        var re = rules[r][1];
        re.lastIndex = i;
        var m = re.exec(text);
        if (m && m[0].length) {
          hit = [rules[r][0], m[0]];
          break;
        }
      }
      if (hit) {
        out += esc(plain) + '<span class="' + hit[0] + '">' + esc(hit[1]) + "</span>";
        plain = "";
        i += hit[1].length;
      } else {
        plain += text[i];
        i += 1;
      }
    }
    return out + esc(plain);
  }

  document.querySelectorAll("pre[data-lang]").forEach(function (pre) {
    var code = pre.querySelector("code") || pre;
    code.innerHTML = highlight(code.textContent, pre.getAttribute("data-lang"));
  });

  // Copy

  function copyText(text, btn, label) {
    var done = function () {
      btn.classList.add("is-done");
      btn.innerHTML = DONE_ICON + (label ? "<span>Copied</span>" : "");
      setTimeout(function () {
        btn.classList.remove("is-done");
        btn.innerHTML = COPY_ICON + (label ? "<span>Copy</span>" : "");
      }, 1400);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done);
      return;
    }
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    document.body.removeChild(ta);
    done();
  }

  document.querySelectorAll(".code").forEach(function (block) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "copy-btn";
    btn.setAttribute("aria-label", "Copy code");
    btn.innerHTML = COPY_ICON + "<span>Copy</span>";
    btn.addEventListener("click", function () {
      var pre = block.querySelector("pre:not([hidden])");
      if (pre) copyText(pre.textContent.replace(/\n$/, ""), btn, true);
    });
    block.appendChild(btn);
  });

  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    btn.innerHTML = COPY_ICON;
    btn.addEventListener("click", function () {
      var src = document.getElementById(btn.getAttribute("data-copy"));
      if (src) copyText(src.textContent.trim(), btn, false);
    });
  });

  // Code tabs, synced across the page by data-group

  function selectTab(block, name) {
    var found = false;
    block.querySelectorAll(".code__tab").forEach(function (tab) {
      var on = tab.getAttribute("data-tab") === name;
      if (on) found = true;
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (!found) return;
    block.querySelectorAll("pre[data-tab]").forEach(function (pre) {
      pre.hidden = pre.getAttribute("data-tab") !== name;
    });
  }

  var blocks = document.querySelectorAll(".code[data-group]");
  blocks.forEach(function (block) {
    var group = block.getAttribute("data-group");
    var saved = null;
    try {
      saved = localStorage.getItem("sr-tab-" + group);
    } catch (e) {}
    var first = block.querySelector(".code__tab");
    selectTab(block, saved || (first && first.getAttribute("data-tab")));
    block.querySelectorAll(".code__tab").forEach(function (tab) {
      tab.setAttribute("role", "tab");
      tab.addEventListener("click", function () {
        var name = tab.getAttribute("data-tab");
        try {
          localStorage.setItem("sr-tab-" + group, name);
        } catch (e) {}
        var top = block.getBoundingClientRect().top;
        document.querySelectorAll('.code[data-group="' + group + '"]').forEach(function (b) {
          selectTab(b, name);
        });
        window.scrollBy(0, block.getBoundingClientRect().top - top);
      });
    });
  });

  // Heading anchors and table of contents

  var content = document.querySelector(".prose");
  var toc = document.querySelector("[data-toc]");
  if (content) {
    var heads = content.querySelectorAll("h2[id], h3[id]");
    heads.forEach(function (h) {
      var a = document.createElement("a");
      a.className = "anchor";
      a.href = "#" + h.id;
      a.setAttribute("aria-label", "Link to this section");
      a.textContent = "#";
      h.appendChild(a);
    });

    if (toc) {
      var links = [];
      content.querySelectorAll("h2[id], h3[id][data-toc-item]").forEach(function (h) {
        var link = document.createElement("a");
        link.href = "#" + h.id;
        link.textContent = h.getAttribute("data-toc-label") || h.firstChild.textContent.trim();
        if (h.tagName === "H3") link.className = "toc--h3";
        toc.appendChild(link);
        links.push([h, link]);
      });

      var sideLinks = Array.from(document.querySelectorAll(".sidebar a[data-section]"));
      var spy = function () {
        var current = null;
        // The last section passed that has a sidebar link; else the page's first link
        var side = sideLinks[0];
        for (var i = 0; i < links.length; i++) {
          if (links[i][0].getBoundingClientRect().top >= 120) continue;
          current = links[i];
          var id = current[0].id;
          side =
            sideLinks.find(function (a) {
              return a.getAttribute("data-section") === id;
            }) || side;
        }
        links.forEach(function (pair) {
          pair[1].classList.toggle("is-active", pair === current);
        });
        sideLinks.forEach(function (a) {
          a.classList.toggle("is-active", a === side);
        });
      };
      window.addEventListener("scroll", spy, { passive: true });
      spy();
    }
  }
})();
