import {useGSAP} from '@gsap/react';
import gsap from 'gsap';
import {ScrollTrigger} from 'gsap/ScrollTrigger';
import type {RefObject} from 'react';

/** Progressive card reveal: cards below the fold start hidden and rise into view on scroll.
 *  Cards already in view at mount are left untouched so content is never stuck invisible. */
export default function useHotelListMotion(scope: RefObject<HTMLDivElement | null>, signature: string) {
  useGSAP((_context, contextSafe) => {
    const grid = scope.current;
    if (!grid || typeof window.matchMedia !== 'function' ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    gsap.registerPlugin(ScrollTrigger, useGSAP);
    const cards = Array.from(grid.querySelectorAll<HTMLElement>('.recall-hotel-group'));
    if (cards.length===0) return;
    // Only pre-hide cards that are still below the fold; already-visible cards stay visible.
    const fold = window.innerHeight * 0.96;
    cards.forEach(card => {
      if (card.getBoundingClientRect().top > fold) {
        gsap.set(card, {opacity: 0, y: 26});
      }
    });
    const triggers = ScrollTrigger.batch(cards, {
      start: 'top 92%', once: true, interval: .06, batchMax: 4,
      onEnter: contextSafe!(group => {
        if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
        gsap.to(group, {
          opacity: 1, y: 0, duration: .5, stagger: .06, ease: 'power3.out',
          clearProps: 'transform,opacity',
        });
      }),
    });
    ScrollTrigger.refresh();
    return () => triggers.forEach(trigger => trigger.kill());
  }, {scope, dependencies: [signature], revertOnUpdate: true});
}
