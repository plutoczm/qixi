import {useGSAP} from '@gsap/react';
import gsap from 'gsap';
import {ScrollTrigger} from 'gsap/ScrollTrigger';
import type {RefObject} from 'react';

export default function useCinematicMotion(scope: RefObject<HTMLDivElement | null>, resultId?: string) {
  useGSAP(() => {
    const root=scope.current;
    if (!root || typeof window.matchMedia!=='function') return;

    gsap.registerPlugin(ScrollTrigger);
    const media=gsap.matchMedia(root);
    media.add('(prefers-reduced-motion: no-preference)', () => {
      gsap.fromTo('.hero-scene', {opacity:.75,y:8}, {
        opacity:1,y:0,duration:.35,ease:'power2.out',clearProps:'transform,opacity',
      });
      const header=root.querySelector('.site-header');
      if (!header) return;
      ScrollTrigger.create({
        trigger:root,start:'top -64px',end:'bottom top',
        onToggle:self=>header.classList.toggle('is-scrolled',self.isActive),
      });
      return ()=>header.classList.remove('is-scrolled');
    });
    media.add('(min-width: 900px) and (prefers-reduced-motion: no-preference)', () => {
      const scene=root.querySelector('.hero-scene');
      if (!scene) return;
      gsap.to('.scene-picture img', {yPercent:-4,scale:1.06,ease:'none',
        scrollTrigger:{trigger:scene,start:'top 16%',end:'bottom top',scrub:.6}});
    });
    return ()=>media.revert();
  }, {scope});

  useGSAP(() => {
    const root=scope.current;
    if (!resultId || !root || typeof window.matchMedia!=='function' ||
      !window.matchMedia('(prefers-reduced-motion: no-preference)').matches) return;
    gsap.fromTo(root.querySelector('[data-results-arrival]'), {opacity:.8,y:6}, {
      opacity:1,y:0,duration:.24,ease:'power2.out',clearProps:'transform,opacity',
    });
  }, {scope,dependencies:[resultId],revertOnUpdate:true});
}
