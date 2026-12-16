// Labels and colours shared by the pages.
export const FAM_COLOR = {
  dense: 'var(--c1)', entropy: 'var(--c4)', chunked: 'var(--c5)', sparsefmt: 'var(--c2)', maskval: 'var(--c3)', novel: 'var(--c6)', 'novel-dense': 'var(--ink2)',
}
export const FAM_ORDER = ['dense', 'entropy', 'chunked', 'sparsefmt', 'maskval', 'novel', 'novel-dense']
export const DS_LABEL = {
  sim_precip3d: 'Simulated precipitation (78% zeros)', era5_tp: 'ERA5 precipitation (33% zeros)', era5_tp_wet01: 'ERA5 precipitation, < 0.1 mm set to 0 (83% zeros)',
  mrms_rate: 'MRMS radar rain rate (97% zeros)', goes_acha: 'GOES cloud-top height (30% fill)',
}
export const dsName = (d) => DS_LABEL[d] ?? d.replace(/^sweep_/, 'sweep: ').replaceAll('_', ' ')
