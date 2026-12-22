window.MathJax = {
  tex: {
    inlineMath: [['\\(', '\\)'], ['$', '$']],
    displayMath: [['\\[', '\\]'], ['$$', '$$']],
    processEscapes: true,
    processEnvironments: true,
    tags: 'ams'
  },
  options: {
    ignoreHtmlClass: '.*',
    processHtmlClass: 'arithmatex|js-inline-math|js-display-math'
  },
  chtml: {
    displayAlign: 'center'
  }
};
