import { knowledgeClient } from './clients'
import { prepareKnowledgeImage } from '@/utils/prepareKnowledgeImage'

const SILENT = { showLoading: false, suppressToast: true }

export async function uploadKnowledgeImage(libraryId, file, onProgress) {
  const prepared = await prepareKnowledgeImage(file)
  const form = new FormData()
  form.append('file', prepared)
  return knowledgeClient.post(`/libraries/${libraryId}/assets`, form, {
    ...SILENT,
    timeout: 180000,
    onUploadProgress: event => {
      if (event.total && onProgress) onProgress(Math.round(event.loaded / event.total * 100))
    },
  })
}

export function getKnowledgeImageBlob(assetId) {
  return knowledgeClient.get(`/assets/${assetId}/content`, {
    ...SILENT,
    responseType: 'blob',
  })
}

export function deleteTemporaryKnowledgeImage(assetId) {
  return knowledgeClient.delete(`/assets/${assetId}`, SILENT)
}

export function listAiProfiles(targetLibraryId = null, config = {}) {
  return knowledgeClient.get('/ai-profiles', {
    params: targetLibraryId ? { target_library_id: targetLibraryId } : {},
    showLoading: false,
    ...config,
  })
}

export function createAiProfile(data) {
  return knowledgeClient.post('/ai-profiles', data)
}

export function updateAiProfile(profileId, data) {
  return knowledgeClient.put(`/ai-profiles/${profileId}`, data)
}

export function deleteAiProfile(profileId) {
  return knowledgeClient.delete(`/ai-profiles/${profileId}`)
}

export function listAiPresetCandidates(config = {}) {
  return knowledgeClient.get('/ai-profiles/preset-candidates', { showLoading: false, ...config })
}

export function listAiLibraryCandidates(config = {}) {
  return knowledgeClient.get('/ai-profiles/library-candidates', { showLoading: false, ...config })
}

export function listAiProfileLogs(profileId, config = {}) {
  return knowledgeClient.get(`/ai-profiles/${profileId}/logs`, { showLoading: false, ...config })
}

export function previewAiRetrieval(profileId, data) {
  return knowledgeClient.post(`/ai-profiles/${profileId}/retrieval-preview`, data)
}

export function testAiProfile(profileId, data) {
  return knowledgeClient.post(`/ai-profiles/${profileId}/test`, data)
}

export function createDocumentAiJob(documentId, data) {
  return knowledgeClient.post(`/documents/${documentId}/ai-jobs`, data, SILENT)
}

export function listDocumentAiJobs(documentId, config = {}) {
  return knowledgeClient.get(`/documents/${documentId}/ai-jobs`, { ...SILENT, ...config })
}

export function getDocumentAiJob(jobId, config = {}) {
  return knowledgeClient.get(`/ai-jobs/${jobId}`, { ...SILENT, ...config })
}

export function cancelDocumentAiJob(jobId) {
  return knowledgeClient.post(`/ai-jobs/${jobId}/cancel`, {}, SILENT)
}

export function applyDocumentAiJob(jobId) {
  return knowledgeClient.post(`/ai-jobs/${jobId}/apply`, {}, SILENT)
}

export function listDisclosures(params = {}, config = {}) {
  return knowledgeClient.get('/disclosures', { params, showLoading: false, suppressToast: true, ...config })
}

export function importDisclosures() {
  return knowledgeClient.post('/disclosures/import', {})
}

export function approveDisclosure(disclosureId, data) {
  return knowledgeClient.post(`/disclosures/${disclosureId}/approve`, data)
}

export function returnDisclosure(disclosureId, returnNote) {
  return knowledgeClient.post(`/disclosures/${disclosureId}/return`, { return_note: returnNote })
}

export function blockDisclosure(disclosureId, returnNote = '') {
  return knowledgeClient.post(`/disclosures/${disclosureId}/block`, { return_note: returnNote })
}

export function getKnowledgeMetaOptions(params = {}, config = {}) {
  return knowledgeClient.get('/meta-options', { params, showLoading: false, suppressToast: true, ...config })
}

export function getRevisionMeta(revisionId, config = {}) {
  return knowledgeClient.get(`/revisions/${revisionId}/meta`, { showLoading: false, suppressToast: true, ...config })
}

export function updateRevisionMeta(revisionId, data) {
  return knowledgeClient.put(`/revisions/${revisionId}/meta`, data)
}

export function withdrawDocument(documentId, reason) {
  return knowledgeClient.post(`/documents/${documentId}/withdraw`, { reason })
}

export function revertDocument(documentId, revisionId) {
  return knowledgeClient.post(`/documents/${documentId}/revert`, { revision_id: revisionId })
}

export function listDocumentRevisions(documentId, config = {}) {
  return knowledgeClient.get(`/documents/${documentId}/revisions`, { showLoading: false, suppressToast: true, ...config })
}

export function taintRevision(revisionId, reason) {
  return knowledgeClient.post(`/revisions/${revisionId}/taint`, { reason })
}

export function untaintRevision(revisionId) {
  return knowledgeClient.delete(`/revisions/${revisionId}/taint`)
}

export function listRevisionFlags(params = {}, config = {}) {
  return knowledgeClient.get('/revision-flags', { params, showLoading: false, suppressToast: true, ...config })
}

export function getRevisionImpact(revisionId, config = {}) {
  return knowledgeClient.get(`/revisions/${revisionId}/impact`, { showLoading: false, suppressToast: true, ...config })
}

export function getKnowledgeVisibilityDiagnosis(params = {}, config = {}) {
  return knowledgeClient.get('/admin/visibility', {
    params,
    showLoading: false,
    suppressToast: true,
    ...config,
  })
}

export function updateKnowledgeLibrary(libraryId, data) {
  return knowledgeClient.patch(`/libraries/${libraryId}`, data)
}

export function getKnowledgeLibraryMembers(libraryId, config = {}) {
  return knowledgeClient.get(`/libraries/${libraryId}/members`, {
    showLoading: false,
    suppressToast: true,
    ...config,
  })
}

export function replaceKnowledgeLibraryMembers(libraryId, members) {
  return knowledgeClient.put(`/libraries/${libraryId}/members`, { members })
}

export function addKnowledgeLibraryMember(libraryId, data) {
  return knowledgeClient.post(`/libraries/${libraryId}/members`, data)
}

export function listKnowledgeUpdateItems(params = {}, config = {}) {
  return knowledgeClient.get('/update-items', { params, showLoading: false, suppressToast: true, ...config })
}

export function getKnowledgeUpdateItem(itemId, config = {}) {
  return knowledgeClient.get(`/update-items/${itemId}`, { showLoading: false, suppressToast: true, ...config })
}

export function submitKnowledgeUpdateItem(data) {
  return knowledgeClient.post('/update-items', data)
}

export function markKnowledgeUpdateItemDone(itemId, handleNote = '') {
  return knowledgeClient.post(`/update-items/${itemId}/done`, { handle_note: handleNote || null })
}

export function ignoreKnowledgeUpdateItem(itemId, handleNote) {
  return knowledgeClient.post(`/update-items/${itemId}/ignore`, { handle_note: handleNote })
}
