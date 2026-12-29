(function () {
  "use strict";
  var year = String(new Date().getFullYear());
  var nodes = document.querySelectorAll("[data-year]");
  for (var i = 0; i < nodes.length; i++) {
    nodes[i].textContent = year;
  }
})();
