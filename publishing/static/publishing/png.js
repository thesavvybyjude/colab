// Turn the on-screen SVG into a PNG in the browser (no server image library needed).
document.querySelectorAll("button.png").forEach(function (btn) {
  btn.addEventListener("click", function () {
    var svg = btn.closest("figure").querySelector("svg");
    if (!svg) return;
    var size = btn.dataset.size.split("x"), w = +size[0], h = +size[1];
    var img = new Image(), data = new XMLSerializer().serializeToString(svg);
    img.onload = function () {
      var c = document.createElement("canvas"); c.width = w; c.height = h;
      c.getContext("2d").drawImage(img, 0, 0, w, h);
      var a = document.createElement("a"); a.download = "colab-" + w + "x" + h + ".png"; a.href = c.toDataURL("image/png"); a.click();
    };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(data);
  });
});
