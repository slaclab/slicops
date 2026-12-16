<!--
   A titled group of rows. Hidden when none of its fields are visible.
 -->
<template>
    <div
        v-if="isVisible"
        class="card mb-3"
    >
        <div class="card-header py-1 small fw-semibold text-uppercase text-body-secondary">
            {{ label }}
        </div>
        <div class="card-body pt-2 pb-0">
            <VRows
                :rows="rows"
                :ctx="ctx"
            />
        </div>
    </div>
</template>

<script setup>
 import { computed } from 'vue';
 import VRows from '@/components/layout/VRows.vue';

 const props = defineProps({
     label: String,
     rows: Object,
     ctx: Object,
 });

 const fields = (rows) => rows.flatMap((r) => {
     if (r.layout === 'cell') {
         return [r.field];
     }
     if (r.layout === 'cell_group') {
         return r.cells.map((c) => c.field);
     }
     if (r.layout === 'cols') {
         return r.cols.flatMap((c) => fields(c.rows));
     }
     if (r.layout === 'section') {
         return fields(r.rows);
     }
     return [];
 });

 const isVisible = computed(() => fields(props.rows).some((f) => props.ctx[f].ui.visible));
</script>
