(() => {
  'use strict';
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const scene = document.querySelector('#topo');
  const stage = document.querySelector('.cinema-stage');
  const progress = document.querySelector('#prog');
  let busy = false;
  function draw() {
    busy = false;
    const height = document.documentElement.scrollHeight - innerHeight;
    if (progress) progress.style.width = `${height > 0 ? scrollY / height * 100 : 0}%`;
    if (!stage || reduced.matches) return;
    const rect = scene.getBoundingClientRect();
    if (rect.bottom < 0 || rect.top > innerHeight) return;
    const amount = Math.min(1, Math.max(0, -rect.top / Math.max(1, rect.height - innerHeight)));
    stage.style.setProperty('--camera-scale', (1.1 + amount * .15).toFixed(3));
    stage.style.setProperty('--copy-y', `${-amount * 55}px`);
    stage.style.setProperty('--copy-opacity', String(1 - Math.max(0, amount - .65) * .8));
  }
  function schedule() { if (!busy) { busy = true; requestAnimationFrame(draw); } }
  addEventListener('scroll', schedule, { passive: true });
  addEventListener('resize', schedule, { passive: true });
  reduced.addEventListener('change', () => {
    stage?.style.removeProperty('--camera-scale');
    stage?.style.removeProperty('--copy-y');
    stage?.style.removeProperty('--copy-opacity');
    schedule();
  });
  draw();
  const toggle = document.querySelector('[data-menu-toggle]');
  const menu = document.querySelector('#menu');
  toggle?.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', String(open));
    menu.hidden = !open;
  });
  menu?.querySelectorAll('a').forEach(link => link.addEventListener('click', () => {
    menu.hidden = true;
    toggle?.setAttribute('aria-expanded', 'false');
  }));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menu && !menu.hidden) {
      menu.hidden = true;
      toggle?.setAttribute('aria-expanded', 'false');
      toggle?.focus();
    }
  });
  document.querySelectorAll('[data-carrossel]').forEach(carousel => {
    const track = carousel.querySelector('[data-carrossel-trilho]');
    const slides = [...carousel.querySelectorAll('[data-slide]')];
    const dots = [...carousel.querySelectorAll('[data-carrossel-ir]')];
    let current = 0;
    function show(index) {
      current = (index + slides.length) % slides.length;
      track.style.transform = `translateX(-${current * 100}%)`;
      slides.forEach((slide, i) => slide.setAttribute('aria-hidden', String(i !== current)));
      dots.forEach((dot, i) => { dot.setAttribute('aria-pressed', String(i === current)); });
    }
    const buttons = [...carousel.querySelectorAll('button')];
    buttons.find(b => /anterior/i.test(b.getAttribute('aria-label') || b.textContent))?.addEventListener('click', () => show(current - 1));
    buttons.find(b => /próximo/i.test(b.getAttribute('aria-label') || b.textContent))?.addEventListener('click', () => show(current + 1));
    dots.forEach((dot, i) => dot.addEventListener('click', () => show(i)));
    carousel.addEventListener('keydown', event => {
      if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') { event.preventDefault(); show(current + (event.key === 'ArrowRight' ? 1 : -1)); }
    });
    show(0);
  });
  const unit = document.querySelector('#filtro-unidade');
  unit?.addEventListener('change', () => unit.form?.requestSubmit());
  // Quem pede os horários diretamente já chega com a consulta aberta.
  const hours = document.querySelector('.horarios-discretos');
  document.querySelectorAll('a[href="#turmas"]').forEach(link => link.addEventListener('click', () => {
    if (hours) hours.open = true;
  }));
  if (location.hash === '#turmas' && hours) hours.open = true;
})();
