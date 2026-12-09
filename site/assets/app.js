// two-bars brief page: switch briefs, and click a verb chip to see the passage behind it.
// Vanilla JavaScript, no build step, no network calls. Data comes from the JSON block that
// `make site` writes into the page.
(function () {
  "use strict";

  var dataNode = document.getElementById("briefs-data");
  if (!dataNode) return;
  var data = JSON.parse(dataNode.textContent);
  var byId = {};
  data.briefs.forEach(function (b) {
    byId[b.id] = b;
  });

  var panel = document.getElementById("evidence");
  var picker = document.getElementById("brief-picker");

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  // Text with the first occurrence of `mark` highlighted, built from text nodes only.
  function highlighted(text, mark) {
    var p = el("p", "passage");
    var i = mark ? text.indexOf(mark) : -1;
    if (i < 0) {
      p.textContent = text;
      return p;
    }
    p.appendChild(document.createTextNode(text.slice(0, i)));
    p.appendChild(el("mark", null, mark));
    p.appendChild(document.createTextNode(text.slice(i + mark.length)));
    return p;
  }

  function showBrief(id) {
    var sections = document.querySelectorAll("section.brief");
    for (var i = 0; i < sections.length; i++) {
      sections[i].hidden = sections[i].getAttribute("data-brief") !== id;
    }
    var buttons = picker ? picker.querySelectorAll("button") : [];
    for (var j = 0; j < buttons.length; j++) {
      var on = buttons[j].getAttribute("data-brief") === id;
      buttons[j].setAttribute("aria-pressed", on ? "true" : "false");
    }
    clearPanel();
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", "#" + id);
    }
  }

  function clearPanel() {
    if (!panel) return;
    panel.textContent = "";
    panel.appendChild(el("h2", null, "Receipt"));
    panel.appendChild(
      el("p", "hint", "Click a colored chip to see the source passage and the checks.")
    );
  }

  function showClaim(briefId, index) {
    var b = byId[briefId];
    if (!b || !panel) return;
    var c = b.claims[index];
    panel.textContent = "";
    var head = el("h2", null, c.verb);
    head.className = "verb-" + c.verb_slug;
    panel.appendChild(head);
    panel.appendChild(el("p", "sentence", c.text));
    if (c.question) {
      panel.appendChild(el("h3", null, "Ask the customer"));
      panel.appendChild(el("p", "question", c.question));
    }
    if (c.math) {
      panel.appendChild(el("h3", null, "The math"));
      panel.appendChild(el("pre", "math", c.math));
    }
    var ask = c.verb === "Ask it";
    var status = ask ? "premise verified; conclusion not checked (asked as a question)" : c.status;
    panel.appendChild(el("h3", null, "Status: " + status));
    panel.appendChild(el("p", "reason", c.reason));
    if (c.evidence.length) {
      panel.appendChild(el("h3", null, "Source"));
      c.evidence.forEach(function (e) {
        var box = el("div", "source");
        box.appendChild(el("p", "source-kind", e.source));
        box.appendChild(highlighted(e.text, e.highlight));
        if (e.source === "XBRL fact" && data.spans_pending) {
          box.appendChild(el("p", "hint", "Filing passage pending: www.sec.gov needs a " +
            "User-Agent with a contact (SEC_USER_AGENT, then make snapshot). Showing the XBRL " +
            "fact the filing reported."));
        }
        if (e.data_url) {
          var d = el("a", null, "XBRL data on data.sec.gov");
          d.href = e.data_url;
          d.target = "_blank";
          d.rel = "noopener noreferrer";
          box.appendChild(d);
          box.appendChild(document.createTextNode(" "));
        }
        if (e.url) {
          var a = el("a", null, "Open on sec.gov");
          if (e.url.indexOf("wikidata.org") >= 0) a.textContent = "Open on wikidata.org";
          a.href = e.url;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          box.appendChild(a);
        }
        panel.appendChild(box);
      });
    } else {
      panel.appendChild(el("p", "hint", "No source passage: nothing in the record backs it."));
    }
    var list = el("ul", "checks");
    c.checks.forEach(function (k) {
      var mark = k.passed === true ? "pass" : k.passed === false ? "fail" : "pending";
      var li = el("li", "check-" + mark, k.name + " (" + mark + "): " + k.detail);
      list.appendChild(li);
    });
    if (ask) {
      list.appendChild(el("li", "check-pending",
        "conclusion (not checked): rewritten as a question for the customer"));
    }
    panel.appendChild(el("h3", null, "Checks"));
    panel.appendChild(list);
    panel.focus({ preventScroll: true });
  }

  document.addEventListener("click", function (ev) {
    var t = ev.target;
    if (!(t instanceof Element)) return;
    var chip = t.closest("button.chip");
    if (chip) {
      showClaim(chip.getAttribute("data-brief"), Number(chip.getAttribute("data-index")));
      return;
    }
    var pick = t.closest("#brief-picker button");
    if (pick) showBrief(pick.getAttribute("data-brief"));
  });

  // "#<brief id>" opens a brief; "#<brief id>/<n>" also opens the receipt of sentence n.
  var start = window.location.hash.slice(1).split("/");
  showBrief(byId[start[0]] ? start[0] : data.default_brief);
  if (byId[start[0]] && start.length > 1) showClaim(start[0], Number(start[1]));
})();
