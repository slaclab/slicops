<!--
   A read-only table. The field value is {rows: [[label, value, ...], ...]} with
   optional columns (header labels). A row shorter than the header spans the rest.
 -->
<template>
    <VLabel
        :field="field"
        :ctx="ctx"
    />
    <table class="table table-sm mb-0">
        <thead v-if="columns.length">
            <tr>
                <th
                    v-for="(c, i) in columns"
                    :class="i ? 'text-end' : ''"
                    scope="col"
                >{{ c }}</th>
            </tr>
        </thead>
        <tbody>
            <tr v-for="row in rows" :key="row[0]">
                <th scope="row" class="fw-normal text-body-secondary">{{ row[0] }}</th>
                <td
                    v-for="(v, i) in row.slice(1)"
                    :colspan="i === row.length - 2 ? Math.max(1, columns.length - row.length + 1) : 1"
                    class="text-end slicops-table-value"
                >{{ v }}</td>
            </tr>
        </tbody>
    </table>
</template>

<script setup>
 import { computed } from 'vue';
 import VLabel from '@/components/widget/VLabel.vue';

 const props = defineProps({
     field: String,
     ctx: Object,
 });

 // Object values are passed as function accessors (see VApp lessReactiveCtx)
 const value = computed(() => {
     const v = props.ctx[props.field].value;
     return (v && v()) || {};
 });
 const columns = computed(() => value.value.columns || []);
 const rows = computed(() => value.value.rows || []);
</script>

<style scoped>
 /*
    UI font with equal width digits, so values do not shift as they update.
    Monospace fonts were avoided: most mark the zero with a slash or dot.
  */
 .slicops-table-value {
     font-variant-numeric: tabular-nums;
 }
</style>
