<!--
   The HTML CANVAS part of a heatmap.
 -->
<template>
    <canvas></canvas>
</template>

<script setup>
 import * as d3 from 'd3';
 import { onMounted, watch } from 'vue';

 const props = defineProps({
     width: Number,
     height: Number,
     plot: Function,
     zoomOffsets: Object,
     colorMap: String,
 });

 let context = null;
 let cacheCanvas = null;
 let colorScale = null;
 let previousValues = {};

 const initImage = () => {
     const d = props.plot();
     cacheCanvas.width = d.raw_pixels[0].length;
     cacheCanvas.height = d.raw_pixels.length;
     // color_range is a fixed range (e.g. from bit depth), otherwise autoscale
     colorScale.domain(d.color_range || [
         d3.min(d.raw_pixels, (row) => d3.min(row)),
         d3.max(d.raw_pixels, (row) => d3.max(row)),
     ]);
     colorScale.clamp(true);
     const imageData = context.getImageData(0, 0, cacheCanvas.width, cacheCanvas.height);
     const xSize = d.raw_pixels[0].length;
     const ySize = d.raw_pixels.length;
     for (let yi = 0, p = -1; yi < ySize; ++yi) {
         for (let xi = 0; xi < xSize; ++xi) {
             const c = d3.rgb(colorScale(d.raw_pixels[yi][xi]));
             imageData.data[++p] = c.r;
             imageData.data[++p] = c.g;
             imageData.data[++p] = c.b;
             imageData.data[++p] = 255;
         }
     }
     cacheCanvas.getContext('2d').putImageData(imageData, 0, 0);
     previousValues.plot = props.plot;
     previousValues.colorMap = props.colorMap;
 };

 const refresh = () => {
     const c = d3.select('canvas').node();
     c.width = props.width;
     c.height = props.height;
     context.imageSmoothingEnabled = false;
     context.drawImage(cacheCanvas, ...props.zoomOffsets);
 };

 onMounted(() => {
     colorScale = d3.scaleSequential(d3["interpolate" + props.colorMap]);
     context = d3.select('canvas').node().getContext('2d', { willReadFrequently: true });
     cacheCanvas = document.createElement('canvas');
     initImage();
     refresh();
 });

 watch(props, () => {
     if (cacheCanvas) {
         if (
             previousValues.plot !== props.plot
             || previousValues.colorMap !== props.colorMap
         ) {
             colorScale = d3.scaleSequential(d3["interpolate" + props.colorMap]);
             initImage();
         }
         refresh();
     }
 });
</script>
