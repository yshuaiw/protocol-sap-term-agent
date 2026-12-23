// Open parameters understood by the PDF readers built into Edge/Chrome and Firefox.
export const pdfAddress = (address, page) => `${address}#page=${page}&view=FitH&navpanes=0`;
// Browsers have no built-in Word reader, so a DOCX original can only be downloaded.
export const opensInReader = document => !!document && document.format !== 'docx';
