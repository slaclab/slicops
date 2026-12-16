<!--
   A collection of cells displayed horizontally in a row.
 -->
<template>
    <div class="d-flex flex-wrap align-items-end column-gap-3">
        <div v-for="cell of cells">
            <!-- TODO(robnagler) need error if not layout cell -->
            <VCell
                :field="cell.field"
                :ctx="ctx"
            />
        </div>
    </div>
</template>

<script setup>
 import VCell from '@/components/layout/VCell.vue';

 const props = defineProps({
     cells: Object,
     ctx: Object,
 });
</script>
