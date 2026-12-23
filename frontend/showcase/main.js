// Same React entry, stylesheet order, typography and motion as the WebView.
import '../src/main.tsx';

const guide = document.getElementById('guide');
const close = document.getElementById('close-guide');

function syncGuide() {
  const target = ['#eval','#design'].includes(location.hash) && document.querySelector(location.hash);
  if (!target) {
    guide.close();
    return;
  }
  if (!guide.open) guide.showModal();
  guide.querySelector('.guide-body').scrollTop = target.offsetTop;
}
close.onclick = () => guide.close();
guide.addEventListener('close', () => {
  if (['#eval','#design'].includes(location.hash)) history.replaceState(null,'',location.pathname);
});
guide.onclick = e => { if (e.target === guide) guide.close(); };
window.addEventListener('hashchange',syncGuide);
syncGuide();
