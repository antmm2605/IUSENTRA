(function () {
  'use strict';

  var STORAGE_FALLBACK = 'iusentra-pct-ai-layout-v1';
  var SESSION_STORAGE_SUFFIX = ':session';
  var HISTORY_LIMIT = 12;
  var DESKTOP_MEDIA = '(min-width: 1181px)';
  var DRAG_MARGIN = 12;
  var MIN_WIDGET_WIDTH = 368;
  var MIN_WIDGET_HEIGHT = 520;
  var MAX_WIDGET_WIDTH = 720;
  var MAX_WIDGET_HEIGHT = 860;
  var DRAG_CLICK_THRESHOLD = 4;
  var state = {
    open: false,
    streaming: false,
    fullscreen: false,
    history: [],
    attachments: [],
    sessionId: null,
    contextWarmStarted: false,
    fascId: null,
    currentBubble: null,
    drag: null,
    resize: null,
    listening: false,
    voiceReplyEnabled: true,
    voiceProfileId: 'lex-it-professional',
    voiceQuality: 'balanced',
    freeWebEnabled: false,
    thinking: null,
    pendingFocus: null,
    runtimeStatusChecked: false,
    runtimeStatusPromise: null,
    contextPrimed: false,
    pageContext: null,
    activeContext: null,
    queryContinuation: null,
    suppressFabClick: false,
  };

  var widget;
  var panel;
  var fab;
  var input;
  var sendButton;
  var statusBar;
  var messages;
  var ctx;
  var ctxLabel;
  var badge;
  var voiceBadge;
  var uploadInput;
  var attachmentsShelf;
  var attachmentOriginals = new Map();
  var presetsShelf;
  var exportButton;
  var fullscreenButton;
  var micButton;
  var freeWebButton;
  var voiceToggleButton;
  var resizeHandle;
  var storageKey = STORAGE_FALLBACK;
  var dragHandle;
  var bridgeConfig = null;

  function query(id) {
    return document.getElementById(id);
  }

  function isDesktop() {
    return window.matchMedia(DESKTOP_MEDIA).matches;
  }

  function isPortableClient() {
    if (bridgeConfig && bridgeConfig.portableDevice) {
      return true;
    }
    var source = String((navigator && (navigator.userAgent || navigator.platform)) || '').toLowerCase();
    if (/android|iphone|ipad|ipod|mobile|tablet|silk|kindle/.test(source)) {
      return true;
    }
    return source.indexOf('mac') !== -1 && Number(navigator && navigator.maxTouchPoints || 0) > 1;
  }

  function clamp(value, min, max) {
    return Math.min(Math.max(value, min), max);
  }

  function finiteNumber(value) {
    var number = Number(value);
    return isFinite(number) ? number : null;
  }

  function boundedDimension(value, min, max, fallback) {
    var safeMax = Math.max(1, Number(max) || 1);
    var safeMin = Math.min(Number(min) || 1, safeMax);
    var candidate = finiteNumber(value);
    if (candidate === null) {
      candidate = finiteNumber(fallback);
    }
    return clamp(candidate === null ? safeMin : candidate, safeMin, safeMax);
  }

  function escapeHtml(value) {
    return String(value || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function prependSocialPrefix(prefix, answer) {
    var cleanPrefix = String(prefix || '').trim();
    var cleanAnswer = String(answer || '').trim();
    if (!cleanPrefix) {
      return cleanAnswer;
    }
    if (!cleanAnswer) {
      return cleanPrefix;
    }
    if (cleanAnswer.toLowerCase().indexOf(cleanPrefix.toLowerCase()) === 0) {
      return cleanAnswer;
    }
    return (cleanPrefix + ' ' + cleanAnswer).trim();
  }

  function lexIconUrl() {
    return (widget && widget.dataset && widget.dataset.lexIconUrl) || '/static/img/lex-mark.png';
  }

  function assistantAvatarMarkup() {
    return (
      '<div class="pct-ai-avatar pct-ai-avatar--ai">' +
        '<img src="' + escapeHtml(lexIconUrl()) + '" alt="" aria-hidden="true" class="pct-ai-brand-mark pct-ai-brand-mark--avatar">' +
      '</div>'
    );
  }

  function tokenFor(tokens, html) {
    var key = '{{LEXHTMLTOKEN' + tokens.length + '}}';
    tokens.push({ key: key, html: html });
    return key;
  }

  function restoreTokens(value, tokens) {
    var html = String(value || '');
    tokens.forEach(function (token) {
      html = html.split(token.key).join(token.html);
    });
    return html;
  }

  function linkHtml(label, url) {
    var documentUrl = String(url || '').replace(/%5f/gi, '_');
    var nativeDocument = /^\/fascicoli\/[a-zA-Z0-9_-]+\/documenti\/[a-zA-Z0-9_-]+\/visualizza$/.test(documentUrl);
    var formDraft = /^\/(?:agenda\/nuovo|scadenziario\/nuova|clienti\/nuovo|soggetti\/nuovo)\?bozza_lex=[a-f0-9-]{36}$/.test(url);
    var safeUrl = escapeHtml(nativeDocument ? documentUrl : url);
    // La shell intercetta il collegamento nella finestra Lex e riusa il lettore del fascicolo.
    return '<a href="' + safeUrl + '"' + (nativeDocument || formDraft ? '' : ' target="_blank"') + ' rel="noopener noreferrer">' + escapeHtml(label || url) + '</a>';
  }

  function renderInlineMarkdown(value) {
    var tokens = [];
    var raw = String(value || '').replace(/`([^`\n]+)`/g, function (_match, code) {
      return tokenFor(tokens, '<code>' + escapeHtml(code) + '</code>');
    });
    raw = raw.replace(/\[((?:\\.|[^\[\]\\]|\[(?:\\.|[^\[\]\\])*\])+)\]\((https?:\/\/[^)\s]+|\/(?![\/\\])[^)\s\\]*)\)/g, function (_match, label, url) {
      return tokenFor(tokens, linkHtml(label.replace(/\\([\\[\]])/g, '$1'), url));
    });
    raw = raw.replace(/(^|[\s(])((?:https?:\/\/)[^\s<)]+?)([.,;:!?)]?)(?=$|\s)/g, function (_match, prefix, url, suffix) {
      return prefix + tokenFor(tokens, linkHtml(url, url)) + (suffix || '');
    });
    // Collegamenti interni scritti tra parentesi («(/strumenti-legali/?tool=garanzia_vizi_vendita)»): diventano
    // collegamenti interi, così i trattini bassi dell'indirizzo non si leggono come corsivo (collaudo 07/12/2026).
    raw = raw.replace(/\((\/(?![\/\\])[A-Za-z0-9_\-\/?=&%.#]+)\)/g, function (_match, url) {
      return '(' + tokenFor(tokens, linkHtml(url, url)) + ')';
    });
    var html = escapeHtml(raw)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/__([^_]+)__/g, '<strong>$1</strong>')
      .replace(/\*([^*\n]+)\*/g, '<em>$1</em>')
      .replace(/(^|[^A-Za-z0-9])_([^_\n]+)_(?![A-Za-z0-9])/g, '$1<em>$2</em>');
    return restoreTokens(html, tokens);
  }

  function isTableSeparator(line) {
    return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(String(line || ''));
  }

  function splitTableRow(line) {
    var value = String(line || '').trim();
    value = value.replace(/^\|/, '').replace(/\|$/, '');
    return value.split('|').map(function (cell) { return cell.trim(); });
  }

  function renderMarkdownTable(rows) {
    if (!rows || rows.length < 2 || !isTableSeparator(rows[1])) {
      return '';
    }
    var headers = splitTableRow(rows[0]);
    var bodyRows = rows.slice(2).map(splitTableRow).filter(function (row) { return row.length > 1; });
    if (!headers.length || !bodyRows.length) {
      return '';
    }
    return (
      '<div class="pct-ai-answer-table-wrap">' +
        '<table class="pct-ai-answer-table">' +
          '<thead><tr>' +
            headers.map(function (cell) { return '<th>' + renderInlineMarkdown(cell) + '</th>'; }).join('') +
          '</tr></thead>' +
          '<tbody>' +
            bodyRows.map(function (row) {
              return '<tr>' + headers.map(function (_header, index) {
                return '<td>' + renderInlineMarkdown(row[index] || '') + '</td>';
              }).join('') + '</tr>';
            }).join('') +
          '</tbody>' +
        '</table>' +
      '</div>'
    );
  }

  function looksLikeLegalDraft(text) {
    var clean = String(text || '').replace(/\r/g, '').trim();
    if (!clean) {
      return false;
    }
    return /\bBOZZA\b[\s\S]{0,120}\b(diffida|messa in mora|lettera|pec|sollecito|contestazione)\b/i.test(clean) ||
      /\bDIFFIDA E MESSA IN MORA\b/i.test(clean) ||
      /\bDati da completare prima dell['’]invio\b/i.test(clean);
  }

  function stripDraftSourceAppendix(answer) {
    var clean = String(answer || '').replace(/\r/g, '').trim();
    if (!looksLikeLegalDraft(clean)) {
      return clean;
    }
    clean = clean.replace(/\s+Fonti consultate[\s\S]*$/i, '');
    clean = clean.replace(/\s+Dato certo[\s\S]*$/i, '');
    clean = clean.replace(/\s+Qualit[àa] della risposta[\s\S]*$/i, '');
    return clean.trim();
  }

  function normalizeLegalDraftLayout(answer) {
    var clean = stripDraftSourceAppendix(answer);
    if (!looksLikeLegalDraft(clean)) {
      return clean;
    }

    clean = clean
      .replace(/^Sintesi operativa\s+/i, '')
      .replace(/^Risposta:\s*/i, '')
      .replace(/^\*{0,2}\s*(BOZZA\s*(?:[—–-]\s*)?(?:DIFFIDA E MESSA IN MORA|LETTERA[^\n.]{0,80}|PEC[^\n.]{0,80}|SOLLECITO[^\n.]{0,80}|CONTESTAZIONE[^\n.]{0,80}))\s*\*{0,2}\s*(?:\n{0,2}-{3,})?/i, '**$1**\n\n---\n\n')
      .replace(/\s*---\s*/g, '\n\n---\n\n');

    clean = clean
      .replace(/\n?>\s*\*\*Dati da completare prima dell['’]invio:\*\*/i, "\n\n**Dati da completare prima dell'invio**")
      .replace(/\s+Dati da completare prima dell['’]invio:\s*/i, "\n\n**Dati da completare prima dell'invio**\n\n")
      .replace(/\s+>\s*-\s+/g, '\n- ')
      .replace(/\n>\s*-\s+/g, '\n- ');

    var nonEmptyLines = clean.split('\n').filter(function (line) { return line.trim(); }).length;
    var hasFlatDraftMarkers = /Spett\.le[\s\S]{0,260}Oggetto:/i.test(clean) ||
      /Fatto[\s\S]{0,220}Diritto/i.test(clean) ||
      /Richiesta formale[\s\S]{0,260}Avvertenza/i.test(clean);
    var isFlatDraft = (nonEmptyLines < 6 && clean.length > 260) || hasFlatDraftMarkers;
    if (isFlatDraft) {
      clean = clean
        .replace(/\s+(\d{1,2}\/\d{1,2}\/\d{4})(?=\s+Spett\.le\b)/i, '\n\n$1\n\n')
        .replace(/\s+(Spett\.le)\s+/i, '\n\n**Spett.le**\n')
        .replace(/\s+(Oggetto:\s*)/i, '\n\n**Oggetto:** ')
        .replace(/\s+(Con la presente,)/i, '\n\n$1')
        .replace(/\s+Fatto\s+/i, '\n\n**Fatto**\n\n')
        .replace(/\s+Diritto\s+/i, '\n\n**Diritto**\n\n')
        .replace(/\s+Richiesta formale\s+/i, '\n\n**Richiesta formale**\n\n')
        .replace(/\s+Si diffida\s+/i, '\n\nSi diffida ')
        .replace(/\s+(1[.)]\s+)/g, '\n$1')
        .replace(/\s+(2[.)]\s+)/g, '\n$1')
        .replace(/\s+(3[.)]\s+)/g, '\n$1')
        .replace(/\s+Avvertenza\s+/i, '\n\n**Avvertenza**\n\n')
        .replace(/\s+(Con osservanza,)/i, '\n\n---\n\n$1')
        .replace(/(\*\*Spett\.le\*\*\n[^\n]+?)\s+(\[[Ii]ndirizzo[^\]]+\])/i, '$1\n$2')
        .replace(/(Con osservanza,)\s+(Avv\.[^\n]+)/i, '$1\n\n$2');
    }

    clean = clean
      .replace(/\n?>\s*\*\*Dati da completare prima dell['’]invio:\*\*/i, "\n\n**Dati da completare prima dell'invio**")
      .replace(/\s+Dati da completare prima dell['’]invio:\s*/i, "\n\n**Dati da completare prima dell'invio**\n\n")
      .replace(/\s+>\s*-\s+/g, '\n- ')
      .replace(/\n>\s*-\s+/g, '\n- ')
      .replace(/(\*\*Dati da completare prima dell['’]invio\*\*)\n(?=- )/i, '$1\n\n');

    clean = clean
      .replace(/\n{3,}/g, '\n\n')
      .replace(/[ \t]+\n/g, '\n')
      .trim();
    return clean;
  }

  function shouldPreserveDocumentLines(lines) {
    if (!lines || lines.length < 2) {
      return false;
    }
    return lines.every(function (line) {
      var clean = String(line || '').trim();
      return clean.length <= 120 || /^(Email|PEC|Tel\.|C\.F\.|P\.IVA|Oggetto:)/i.test(clean);
    });
  }

  function renderMarkdown(text) {
    if (!text) {
      return '';
    }

    var normalizedText = normalizeLegalDraftLayout(text);
    var documentMode = looksLikeLegalDraft(normalizedText);
    var lines = String(normalizedText).replace(/\r/g, '').split('\n');
    var html = [];
    var paragraph = [];
    var listType = '';
    var listItems = [];
    var codeLines = [];
    var inCode = false;

    function flushParagraph() {
      if (!paragraph.length) {
        return;
      }
      var body = shouldPreserveDocumentLines(paragraph)
        ? paragraph.map(renderInlineMarkdown).join('<br>')
        : renderInlineMarkdown(paragraph.join(' '));
      html.push('<p' + (shouldPreserveDocumentLines(paragraph) ? ' class="pct-ai-answer-lines"' : '') + '>' + body + '</p>');
      paragraph = [];
    }

    function flushList() {
      if (!listType || !listItems.length) {
        return;
      }
      html.push(
        '<' + listType + ' class="pct-ai-answer-list">' +
          listItems.map(function (item) { return '<li>' + renderInlineMarkdown(item) + '</li>'; }).join('') +
        '</' + listType + '>'
      );
      listType = '';
      listItems = [];
    }

    function flushCodeBlock() {
      if (!codeLines.length) {
        return;
      }
      html.push('<pre><code>' + escapeHtml(codeLines.join('\n')) + '</code></pre>');
      codeLines = [];
    }

    for (var index = 0; index < lines.length; index += 1) {
      var line = lines[index] || '';
      var trimmed = line.trim();

      if (/^```/.test(trimmed)) {
        if (inCode) {
          flushCodeBlock();
          inCode = false;
        } else {
          flushParagraph();
          flushList();
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeLines.push(line);
        continue;
      }

      if (!trimmed) {
        flushParagraph();
        flushList();
        continue;
      }

      if (/^-{3,}$/.test(trimmed)) {
        flushParagraph();
        flushList();
        html.push('<hr class="pct-ai-answer-rule">');
        continue;
      }

      if (trimmed.indexOf('|') >= 0 && lines[index + 1] && isTableSeparator(lines[index + 1])) {
        var tableRows = [trimmed, lines[index + 1].trim()];
        index += 2;
        while (index < lines.length && String(lines[index] || '').indexOf('|') >= 0 && String(lines[index] || '').trim()) {
          tableRows.push(String(lines[index] || '').trim());
          index += 1;
        }
        index -= 1;
        flushParagraph();
        flushList();
        html.push(renderMarkdownTable(tableRows));
        continue;
      }

      var heading = trimmed.match(/^(#{1,4})\s+(.+)$/);
      if (heading) {
        flushParagraph();
        flushList();
        var level = Math.min(4, Math.max(3, heading[1].length + 2));
        html.push('<h' + level + ' class="pct-ai-answer-heading">' + renderInlineMarkdown(heading[2]) + '</h' + level + '>');
        continue;
      }

      var boldSection = documentMode ? trimmed.match(/^\*\*([^*]{2,90})\*\*$/) : null;
      if (boldSection) {
        flushParagraph();
        flushList();
        html.push('<h4 class="pct-ai-answer-subheading">' + renderInlineMarkdown(boldSection[1]) + '</h4>');
        continue;
      }

      var unordered = trimmed.match(/^[-*+]\s+(.+)$/);
      var ordered = trimmed.match(/^\d+[.)]\s+(.+)$/);
      if (unordered || ordered) {
        flushParagraph();
        var nextListType = ordered ? 'ol' : 'ul';
        if (listType && listType !== nextListType) {
          flushList();
        }
        listType = nextListType;
        listItems.push((ordered || unordered)[1]);
        continue;
      }

      var quote = trimmed.match(/^>\s?(.+)$/);
      if (quote) {
        flushParagraph();
        flushList();
        html.push('<blockquote class="pct-ai-answer-quote">' + renderInlineMarkdown(quote[1]) + '</blockquote>');
        continue;
      }

      flushList();
      paragraph.push(trimmed);
    }

    if (inCode) {
      flushCodeBlock();
    }
    flushParagraph();
    flushList();

    return '<div class="pct-ai-answer' + (documentMode ? ' pct-ai-answer--document' : '') + '">' + html.filter(Boolean).join('') + '</div>';
  }

  function setStatus(message) {
    if (statusBar) {
      statusBar.classList.remove('is-thinking', 'is-reflection');
      statusBar.textContent = message || '';
    }
  }

  function setStatusHtml(html, mode) {
    if (!statusBar) {
      return;
    }
    statusBar.classList.toggle('is-thinking', mode === 'thinking');
    statusBar.classList.toggle('is-reflection', mode === 'reflection');
    statusBar.innerHTML = html || '';
  }

  function browserBridge() {
    return window.IusentraLocalAiBrowserBridge || null;
  }

  function documentsHelper() {
    return window.PctLexDocuments || null;
  }

  function voiceHelper() {
    return window.PctLexVoice || null;
  }

  function scrollBottom() {
    if (messages) {
      messages.scrollTop = messages.scrollHeight;
    }
  }

  function appendMessage(role, content) {
    if (!messages) {
      return null;
    }

    var wrap = document.createElement('div');
    wrap.className = 'pct-ai-msg pct-ai-msg--' + role;
    wrap.innerHTML =
      (role === 'user'
        ? '<div class="pct-ai-avatar pct-ai-avatar--user"><i class="bi bi-person-fill"></i></div>'
        : assistantAvatarMarkup()) +
      '<div class="pct-ai-bubble">' + (content ? renderMarkdown(content) : '<span class="pct-ai-cursor">...</span>') + '</div>';

    messages.appendChild(wrap);
    scrollBottom();
    return wrap.querySelector('.pct-ai-bubble');
  }

  function setBubbleContent(element, content) {
    if (element) {
      element.innerHTML = content ? renderMarkdown(content) : '<span class="pct-ai-cursor">...</span>';
    }
  }

  function setBubbleHtml(element, html) {
    if (element) {
      element.innerHTML = html || '';
    }
  }

  var ACTION_PROMPTS = {
    summary: 'Fammi una sintesi operativa del fascicolo o del tema attivo, con fatti rilevanti, warning e prossimi passi.',
    criticita: 'Trova criticita, rischi aperti, punti mancanti e verifiche residue sul tema attivo.',
    bozza: 'Preparami una bozza operativa iniziale con struttura chiara, warning e dati ancora da completare.',
    fonti: 'Mostrami soltanto le fonti e spiegami quali sono davvero utilizzabili.',
  };

  var SURFACE_PRESETS = {
    fascicolo: {
      label: 'Sintesi del fascicolo',
      prompt: 'Fammi una sintesi del fascicolo attivo: documenti chiave, rischi aperti, cosa manca e prossimi passi.',
    },
    udienza: {
      label: 'Prepara l\'udienza',
      prompt: 'Preparami la prossima udienza con timeline, allegati da vedere, punti critici e verifiche residue.',
    },
    telematico: {
      label: 'Errori del deposito',
      prompt: 'Spiegami errori, warning e stato di import o deposito telematico, con cosa verificare prima del prossimo passo.',
    },
    operativo: {
      label: 'Priorità di oggi',
      prompt: 'Dammi la prossima azione giusta della giornata con priorita, scadenze che stanno diventando problemi e fascicoli da presidiare.',
    },
  };

  function renderWarnings(payload) {
    var warnings = Array.isArray(payload && payload.warnings) ? payload.warnings.filter(Boolean) : [];
    if (!warnings.length) {
      return '';
    }
    return (
      '<div class="pct-ai-callout pct-ai-callout--warning">' +
        '<div class="pct-ai-callout__title"><i class="bi bi-exclamation-triangle me-1"></i>Avvisi</div>' +
        '<ul class="pct-ai-callout__list">' +
          warnings.map(function (item) { return '<li>' + escapeHtml(item) + '</li>'; }).join('') +
        '</ul>' +
      '</div>'
    );
  }

  function renderConfidence(payload) {
    var label = String(payload && (payload.confidenceLabel || payload.confidence_label || '') || '').trim();
    var confidence = Number(payload && payload.confidence || 0);
    var reason = String(payload && (payload.confidenceReason || payload.confidence_reason || '') || '').trim();
    if (!label && !reason && !confidence) {
      return '';
    }
    var badgeClass = 'bg-secondary-subtle text-secondary-emphasis';
    if (label === 'alta') {
      badgeClass = 'bg-success-subtle text-success-emphasis';
    } else if (label === 'media') {
      badgeClass = 'bg-warning-subtle text-warning-emphasis';
    } else if (label === 'bassa') {
      badgeClass = 'bg-danger-subtle text-danger-emphasis';
    }
    return (
      '<div class="pct-ai-callout pct-ai-callout--confidence">' +
        '<div class="pct-ai-callout__title"><i class="bi bi-shield-check me-1"></i>Affidabilita</div>' +
        '<div class="d-flex align-items-center gap-2 flex-wrap">' +
          (label ? '<span class="badge rounded-pill ' + badgeClass + '">' + escapeHtml(label.toUpperCase()) + '</span>' : '') +
          (confidence ? '<span class="small text-muted">score ' + escapeHtml(confidence.toFixed(2)) + '</span>' : '') +
        '</div>' +
        (reason ? '<div class="small text-muted mt-2">' + escapeHtml(reason) + '</div>' : '') +
      '</div>'
    );
  }

  function renderSources(payload) {
    var citations = Array.isArray(payload && payload.citations) ? payload.citations.filter(Boolean) : [];
    var sources = Array.isArray(payload && payload.sources) ? payload.sources.slice(0, 5) : [];
    var items = citations.filter(function (citation) {
      return !sources.some(function (source) {
        return String(source && source.title || '').trim() === String(citation).trim();
      });
    }).map(function (item) {
      return '<li>' + escapeHtml(item) + '</li>';
    });
    sources.forEach(function (item) {
      var title = String(item && (item.title || item.citation || item.id || '') || '').trim();
      var excerpt = String(item && (item.excerpt || item.text || '') || '').trim();
      // Citazione cliccabile: href interno al gestionale (documento del
      // fascicolo, pagina inclusa) reso come link che apre la fonte esatta.
      var href = String(item && (item.href || item.document_href || '') || '').trim();
      var isInternalHref = href.charAt(0) === '/' && href.indexOf('//') !== 0;
      var externalHref = '';
      try {
        var publicUrl = new URL(String(item && item.url || ''));
        if ((publicUrl.protocol === 'https:' || publicUrl.protocol === 'http:') && !publicUrl.username && !publicUrl.password) {
          externalHref = publicUrl.href;
        }
      } catch (_invalidSourceUrl) { /* Una fonte senza URL valido resta testo consultabile. */ }
      var accessLabel = String(item && (item.source_access_label || item.access_label || '') || '').trim();
      if (item && item.source_type === 'web_libero' && item.selection && item.selection.complete_context === false) {
        accessLabel = (accessLabel ? accessLabel + ' · ' : '') + 'Estratti selezionati';
      }
      var requiresCredentials = Boolean(item && item.source_requires_credentials);
      var restricted = Boolean(item && item.source_restricted);
      var badge = accessLabel
        ? '<span class="badge rounded-pill bg-secondary-subtle text-secondary-emphasis me-1">' + escapeHtml(accessLabel) + '</span>'
        : '';
      if (requiresCredentials) {
        badge += '<span class="badge rounded-pill bg-warning-subtle text-warning-emphasis me-1">Credenziali</span>';
      }
      if (restricted) {
        badge += '<span class="badge rounded-pill bg-danger-subtle text-danger-emphasis">Riservata</span>';
      }
      var note = '';
      if (restricted) {
        note = 'Questa fonte non e utilizzabile via web pubblico: serve il portale o il canale dedicato dello studio.';
      } else if (requiresCredentials) {
        note = 'Questa fonte richiede credenziali o abilitazioni dedicate prima della consultazione completa.';
      }
      if (!title && !excerpt) {
        return;
      }
      var titleHtml = isInternalHref
        ? '<a class="fw-semibold pct-ai-source-link" href="' + escapeHtml(href) + '" target="_blank" rel="noopener">' +
            escapeHtml(title || 'Fonte') + ' <i class="bi bi-box-arrow-up-right small"></i></a>'
        : externalHref
          ? '<a class="fw-semibold pct-ai-source-link" href="' + escapeHtml(externalHref) + '" target="_blank" rel="noopener noreferrer">' +
              escapeHtml(title || 'Fonte') + ' <i class="bi bi-box-arrow-up-right small"></i></a>'
          : '<span class="fw-semibold">' + escapeHtml(title || 'Fonte') + '</span>';
      items.push(
        '<li>' +
          titleHtml +
          (badge ? '<div class="mt-1">' + badge + '</div>' : '') +
          (excerpt ? '<div class="small text-muted">' + escapeHtml(excerpt.slice(0, 220)) + '</div>' : '') +
          (note ? '<div class="small text-muted mt-1">' + escapeHtml(note) + '</div>' : '') +
        '</li>'
      );
    });
    if (!items.length) {
      return '';
    }
    return (
      '<div class="pct-ai-callout pct-ai-callout--sources">' +
        '<div class="pct-ai-callout__title"><i class="bi bi-journal-text me-1"></i>Fonti</div>' +
        '<ul class="pct-ai-callout__list">' + items.join('') + '</ul>' +
      '</div>'
    );
  }

  function renderActionPills(payload) {
    var actions = Array.isArray(payload && payload.actions) ? payload.actions.filter(Boolean) : [];
    if (!actions.length) {
      return '';
    }
    return (
      '<div class="pct-ai-action-pills">' +
        actions.map(function (action) {
          var key = String(action.key || '').trim();
          var label = String(action.label || key || '').trim();
          var prompt = ACTION_PROMPTS[key] || label;
          return '<button type="button" class="pct-ai-action-pill" data-lex-action="' + escapeHtml(prompt) + '">' + escapeHtml(label) + '</button>';
        }).join('') +
      '</div>'
    );
  }

  function unifiedChatPayload(payload) {
    var unified = payload && payload.lex_unified_chat && typeof payload.lex_unified_chat === 'object'
      ? payload.lex_unified_chat
      : null;
    if (unified && Array.isArray(unified.renderer_blocks)) {
      return unified;
    }
    if (payload && Array.isArray(payload.message_blocks) && payload.message_blocks.length) {
      return {
        component: payload.chat_component || 'LexUnifiedChat',
        engine: 'Lex Studio Reasoner',
        renderer_blocks: payload.message_blocks,
        actions: Array.isArray(payload.lex_actions) ? payload.lex_actions : [],
      };
    }
    return null;
  }

  function blockIcon(type) {
    var icons = {
      warning: 'exclamation-triangle',
      source_card: 'journal-text',
      template_act_card: 'file-earmark-text',
      case_card: 'folder2-open',
      client_card: 'person-vcard',
      party_card: 'people',
      missing_fields_card: 'exclamation-diamond',
      lex_action_card: 'lightning-charge',
      pec_card: 'envelope-check',
      email_card: 'envelope',
      document_card: 'file-earmark-text',
      attachment_card: 'paperclip',
      deadline_card: 'calendar-check',
      invoice_card: 'receipt',
      payment_card: 'credit-card',
      timeline: 'calendar-week',
      actions: 'lightning-charge',
    };
    return icons[type] || 'info-circle';
  }

  function formatBlockValue(value) {
    if (Array.isArray(value)) {
      return value.map(formatBlockValue).filter(Boolean).join(', ');
    }
    if (value && typeof value === 'object') {
      return Object.keys(value).map(function (key) {
        return String(value[key] || '').trim();
      }).filter(Boolean).join(', ');
    }
    return String(value || '').trim();
  }

  function renderBlockFields(fields) {
    var items = Array.isArray(fields) ? fields.filter(Boolean) : [];
    if (!items.length) {
      return '';
    }
    return (
      '<dl class="pct-ai-card__fields">' +
        items.map(function (field) {
          var label = String(field && field.label || '').trim();
          var value = formatBlockValue(field && field.value);
          if (!label || !value) {
            return '';
          }
          return (
            '<div class="pct-ai-card__field">' +
              '<dt>' + escapeHtml(label) + '</dt>' +
              '<dd>' + escapeHtml(value) + '</dd>' +
            '</div>'
          );
        }).join('') +
      '</dl>'
    );
  }

  function renderBlockItems(items) {
    var rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) {
      return '';
    }
    return (
      '<ul class="pct-ai-callout__list">' +
        rows.map(function (item) { return '<li>' + escapeHtml(formatBlockValue(item)) + '</li>'; }).join('') +
      '</ul>'
    );
  }

  function renderUnifiedAction(action) {
    var label = String(action && action.label || action && action.id || action && action.key || '').trim();
    if (!label) {
      return '';
    }
    var kind = String(action && action.kind || '').trim();
    var icon = String(action && action.icon || (kind === 'mutation' ? 'check2-square' : 'arrow-up-right')).trim();
    var url = String(action && (action.url || action.href) || '').trim();
    var endpoint = String(action && action.endpoint || '').trim();
    var method = String(action && action.method || 'GET').trim().toUpperCase();
    var requiresConfirmation = !!(action && action.requires_confirmation);
    var prompt = String(action && action.prompt || '').trim();
    var confirmationLabel = requiresConfirmation ? '<small>Conferma richiesta</small>' : '';
    var inner = '<i aria-hidden="true" class="bi bi-' + escapeHtml(icon) + '"></i><span>' + escapeHtml(label) + '</span>' + confirmationLabel;
    if (kind === 'fascicolo_form' && /^\/fascicoli\/nuovo\?[^#]+$/.test(url)) {
      return '<button type="button" class="pct-ai-card-action" data-lex-fascicolo-form="' + escapeHtml(url) + '">' + inner + '</button>';
    }
    if (kind === 'riga_estratto_attivo' && /^#riga-bancaria-[a-f0-9]{16}$/.test(url)) {
      return '<a class="pct-ai-card-action" href="' + escapeHtml(url) + '">' + inner + '</a>';
    }
    if (kind === 'agenda_import_file') {
      var attachmentId = String(action.attachment_id || '');
      if (!/^[a-f0-9]{32}$/.test(attachmentId)) return '';
      return '<button type="button" class="pct-ai-card-action" data-lex-import-calendario="' + escapeHtml(attachmentId) + '">' + inner + '</button>';
    }
    if (kind === 'download') {
      var bozzaRtf = /^\/template-atti\/compila\/[A-Za-z0-9_]{1,60}\/bozza-rtf\?/.test(url);
      var documentoArchiviato = /^\/fascicoli\/[A-Za-z0-9_-]+\/documenti\/[A-Za-z0-9_-]+\/scarica(?:\?impronta=[a-f0-9]{64})?$/.test(url);
      var versioneArchiviata = /^\/fascicoli\/[A-Za-z0-9_-]+\/documenti\/[A-Za-z0-9_-]+\/versioni\/(?:attuale|[1-9]\d{0,7})\/scarica\?impronta=[a-f0-9]{64}$/.test(url);
      var allegatoCasella = /^\/email(?:-ordinaria)?\/messaggio\/[A-Za-z0-9_-]+\/allegato\/\d+\?(?:impronta=[a-f0-9]{64}&)?download=1$/.test(url);
      var allegatoEml = /^\/fascicoli\/[A-Za-z0-9_-]+\/documenti\/[A-Za-z0-9_-]+\/allegati-eml\/\d+\?impronta=[a-f0-9]{64}&download=1$/.test(url);
      var allegatoAuditPec = /^\/api\/pec\/messages\/[A-Za-z0-9_-]+\/attachments\/\d+\?impronta=[a-f0-9]{64}$/.test(url);
      var archivioDeposito = /^\/api\/v1\/ui\/(?:amministrativo|tributario)\/fascicoli\/[A-Za-z0-9_-]+\/pacchetto\?revisione=[a-f0-9]{64}$/.test(url);
      var elencoPartiPat = /^\/api\/v1\/ui\/amministrativo\/fascicoli\/[A-Za-z0-9_-]+\/excel-parti\/(?:ricorrente|resistente|controinteressato)\?revisione=[a-f0-9]{64}$/.test(url);
      var moduloPat = /^\/api\/v1\/ui\/pat\/moduli\/preview\/[A-Za-z0-9_-]{24}\?download=1$/.test(url);
      var esportazioneDatabase = url === '/admin/database/export';
      var pacchettoPratiche = /^\/api\/v1\/ui\/import\/quickorganizer\/[a-f0-9]{32}\/(?:pacchetto|originale\/[0-9]+)$/.test(url);
      var avviatorePratiche = /^\/api\/v1\/ui\/import\/quickorganizer\/preparazione\/[a-f0-9]{32}\/avviatore\.cmd\?lex=[a-f0-9]{24}$/.test(url);
      if (!bozzaRtf && !documentoArchiviato && !versioneArchiviata && !allegatoCasella && !allegatoEml &&
          !allegatoAuditPec && !archivioDeposito && !elencoPartiPat && !moduloPat &&
          !esportazioneDatabase && !pacchettoPratiche && !avviatorePratiche) return '';
      return '<a class="pct-ai-card-action" download href="' + escapeHtml(url) + '">' + inner + '</a>';
    }
    if (kind === 'document_tool') {
      if (!documentToolUrl(url)) return '';
      return '<a class="pct-ai-card-action" href="' + escapeHtml(url) + '">' + inner + '</a>';
    }
    if (url) {
      return '<a class="pct-ai-card-action" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">' + inner + '</a>';
    }
    var actionPrompt = prompt || (requiresConfirmation
      ? 'Confermo: ' + label
      : label);
    return (
      '<button type="button" class="pct-ai-card-action" data-lex-action="' + escapeHtml(actionPrompt) + '"' +
      (action && action.query_continuation ? ' data-lex-query-continuation="' + escapeHtml(String(action.query_continuation)) + '"' : '') +
      (endpoint ? ' data-lex-endpoint="' + escapeHtml(endpoint) + '"' : '') +
      (method ? ' data-lex-method="' + escapeHtml(method) + '"' : '') +
      '>' + inner + '</button>'
    );
  }

  function renderCardBlock(block) {
    var type = String(block && block.type || 'source_card').trim();
    var title = String(block && block.title || 'Scheda').trim();
    var subtitle = String(block && block.subtitle || '').trim();
    var url = String(block && block.url || '').trim();
    var actions = Array.isArray(block && block.actions) ? block.actions : [];
    return (
      '<article class="pct-ai-card pct-ai-card--' + escapeHtml(type.replace(/_/g, '-')) + '">' +
        '<div class="pct-ai-card__head">' +
          '<span class="pct-ai-card__icon"><i class="bi bi-' + escapeHtml(blockIcon(type)) + '"></i></span>' +
          '<div class="pct-ai-card__copy">' +
            '<h4>' + escapeHtml(title) + '</h4>' +
            (subtitle ? '<p>' + escapeHtml(subtitle) + '</p>' : '') +
          '</div>' +
        '</div>' +
        renderBlockFields(block && block.fields) +
        renderBlockItems(block && block.items) +
        ((url || actions.length)
          ? '<div class="pct-ai-card__actions">' +
              (url ? renderUnifiedAction({ label: 'Apri', url: url, icon: 'box-arrow-up-right' }) : '') +
              actions.map(renderUnifiedAction).join('') +
            '</div>'
          : '') +
      '</article>'
    );
  }

  function renderSourceBlock(block) {
    var items = Array.isArray(block && block.items) ? block.items.filter(Boolean) : [];
    if (!items.length) {
      return '';
    }
    return (
      '<section class="pct-ai-unified-section pct-ai-unified-section--sources">' +
        '<h4><i class="bi bi-journal-text"></i>' + escapeHtml(block.title || 'Fonti interne') + '</h4>' +
        '<div class="pct-ai-source-grid">' +
          items.map(function (item) {
            var title = String(item && (item.title || item.id || item.source_id) || 'Fonte interna').trim();
            var source = String(item && (item.source_id || item.source_type) || '').trim();
            var url = String(item && item.url || '').trim();
            return (
              '<article class="pct-ai-source-card">' +
                '<div class="pct-ai-source-card__title">' + escapeHtml(title) + '</div>' +
                (source ? '<div class="pct-ai-source-card__meta">' + escapeHtml(source) + '</div>' : '') +
                (url ? '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">Apri fonte</a>' : '') +
              '</article>'
            );
          }).join('') +
        '</div>' +
      '</section>'
    );
  }

  function renderTimelineBlock(block) {
    var items = Array.isArray(block && block.items) ? block.items.filter(Boolean) : [];
    if (!items.length) {
      return '';
    }
    return (
      '<section class="pct-ai-unified-section pct-ai-unified-section--timeline">' +
        '<h4><i class="bi bi-calendar-week"></i>' + escapeHtml(block.title || 'Timeline') + '</h4>' +
        '<ol class="pct-ai-timeline">' +
          items.map(function (item) {
            var date = String(item && (item.date || item.data || item.when) || '').trim();
            var title = String(item && (item.title || item.label || item.source || 'Evento') || '').trim();
            var source = String(item && (item.source || item.source_id || '') || '').trim();
            var url = String(item && (item.url || item.action_url || '') || '').trim();
            return (
              '<li>' +
                '<time>' + escapeHtml(date || 'Data non indicata') + '</time>' +
                '<span>' + escapeHtml(title) + '</span>' +
                (source ? '<small>' + escapeHtml(source) + '</small>' : '') +
                (url ? '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">Apri</a>' : '') +
              '</li>'
            );
          }).join('') +
        '</ol>' +
      '</section>'
    );
  }

  function renderWarningBlock(block) {
    var items = Array.isArray(block && block.items) ? block.items.filter(Boolean) : [];
    if (!items.length) {
      return '';
    }
    return (
      '<div class="pct-ai-callout pct-ai-callout--warning pct-ai-unified-warning">' +
        '<div class="pct-ai-callout__title"><i class="bi bi-exclamation-triangle me-1"></i>' + escapeHtml(block.title || 'Controlli') + '</div>' +
        '<ul class="pct-ai-callout__list">' +
          items.map(function (item) { return '<li>' + escapeHtml(item) + '</li>'; }).join('') +
        '</ul>' +
      '</div>'
    );
  }

  function renderActionsBlock(block) {
    var actions = Array.isArray(block && block.items) ? block.items.filter(Boolean) : [];
    if (!actions.length) {
      return '';
    }
    return (
      '<section class="pct-ai-unified-section pct-ai-unified-section--actions">' +
        '<h4><i class="bi bi-lightning-charge"></i>' + escapeHtml(block.title || 'Azioni operative') + '</h4>' +
        '<div class="pct-ai-card-actions-grid">' + actions.map(renderUnifiedAction).join('') + '</div>' +
      '</section>'
    );
  }

  // I blocchi con placement «top» (le alternative di una risposta preparata su uno strumento non certo) stanno
  // sopra la risposta; tutti gli altri restano sotto, come sempre.
  function renderLexMessageRenderer(payload, placement) {
    var unified = unifiedChatPayload(payload);
    var top = placement === 'top';
    var blocks = (unified && Array.isArray(unified.renderer_blocks) ? unified.renderer_blocks : []).filter(function (block) {
      return (String(block && block.placement || '') === 'top') === top;
    });
    if (!blocks.length) {
      return '';
    }
    var engine = String(unified.engine || 'Lex Studio Reasoner').trim();
    return (
      '<div class="pct-ai-unified-chat" data-lex-component="LexUnifiedChat">' +
        (top ? '' : '<div class="pct-ai-unified-chat__meta">' +
          '<i class="bi bi-cpu"></i><span>' + escapeHtml(engine) + '</span>' +
        '</div>') +
        blocks.map(function (block) {
          var type = String(block && block.type || '').trim();
          if (type === 'warning') {
            return renderWarningBlock(block);
          }
          if (type === 'source_card') {
            return renderSourceBlock(block);
          }
          if (type === 'timeline') {
            return renderTimelineBlock(block);
          }
          if (type === 'sentenza_pdf' || type === 'fatturazione_pdf' || type === 'preventivi_pdf') {
            var pdf = String(block.href || '');
            var percorsiPdf = {
              fatturazione_pdf: /^\/fatturazione\/[a-zA-Z0-9_-]+\/pdf\?viewer=mobile$/,
              preventivi_pdf: /^\/preventivi\/(?:p|conferimento)\/[a-zA-Z0-9_-]+\/pdf\?viewer=mobile$/,
              sentenza_pdf: /^(?:\/fascicoli\/[^/?#%]+\/documenti\/[^/?#%]+\/(?:visualizza(?:\?impronta=[a-f0-9]{64})?|allegati-eml\/\d+\?impronta=[a-f0-9]{64})|\/email\/messaggio\/[a-zA-Z0-9_%.-]+\/allegato\/\d+(?:\?impronta=[a-f0-9]{64})?)(?:#page=[1-9][0-9]{0,5})?$/
            };
            var ammesso = percorsiPdf[type].test(pdf);
            if (!ammesso) return '';
            return '<iframe class="pct-ai-card" width="100%" height="400" loading="lazy" src="' +
              escapeHtml(pdf) + '" title="' + escapeHtml(block.title || 'Anteprima PDF') + '"></iframe>';
          }
          if (type === 'document_text') {
            return '<article class="pct-ai-card"><h4>' + escapeHtml(block.title || 'Documento') + '</h4>' +
              '<p>' + escapeHtml(block.subtitle || '') + '</p><pre>' + escapeHtml(block.text || '') + '</pre>' +
              renderBlockItems(block.items) + '</article>';
          }
          if (type === 'actions') {
            return renderActionsBlock(block);
          }
          return renderCardBlock(block);
        }).join('') +
      '</div>'
    );
  }

  function renderPresetPills() {
    if (!presetsShelf) {
      return;
    }
    presetsShelf.innerHTML = Object.keys(SURFACE_PRESETS).map(function (key) {
      var preset = SURFACE_PRESETS[key];
      return (
        '<button type="button" class="pct-ai-preset-pill" data-lex-preset="' + escapeHtml(key) + '">' +
          '<span class="pct-ai-preset-pill__label">' + escapeHtml(preset.label) + '</span>' +
        '</button>'
      );
    }).join('');
  }

  function runPreset(key) {
    var preset = SURFACE_PRESETS[String(key || '').trim()];
    if (!preset || !input) {
      return;
    }
    input.value = preset.prompt;
    autoResize();
    if (!state.open) {
      setOpen(true);
    }
    send();
  }

  function queryProfile(question) {
    var text = String(question || '').toLowerCase();
    var officialSource = /questione penale|questione civile|qsp|allegato ufficiale|ordinanza di rimessione|corte di cassazione|contentid=|r\.?\s*g\.?\s*(?:n\.?\s*)?\d{1,7}\/\d{4}/.test(text);
    var communicationLookup = /(?:ultima|ultime|ultimo|ricevut|inviat|allegat|mittent|destinatar|casella|mostra|cerca|trova|leggi|quale|quali).*(?:pec|email|mail|messagg|posta)|(?:pec|email|mail|messagg|posta).*(?:ultima|ultime|ultimo|ricevut|inviat|allegat|mittent|destinatar|casella|mostra|cerca|trova|leggi|quale|quali)/.test(text);
    var studioLookup = communicationLookup || /(?:mostra|cerca|trova|dammi|dimmi|quale|quali|cosa ho|situazione|quadro|contesto).*(?:studio|cliente|fascicol|pratica|agenda|scadenz|soggett|preventiv|fattur|pagament)|(?:studio|cliente|fascicol|pratica|agenda|scadenz|soggett|preventiv|fattur|pagament).*(?:mostra|cerca|trova|dammi|dimmi|quale|quali|cosa ho|situazione|quadro|contesto|oggi|settimana|urgenti)/.test(text);
    return {
      liveWeb: !studioLookup && (officialSource || /ultima|ultime|oggi|aggiornat|recente|sentenza|cassazione|tar|consiglio di stato|norma|normativa|decreto/.test(text)),
      documents: !officialSource && !studioLookup && /document|allegat|verbale|memoria|ricorso|atto|bozza/.test(text),
      deadlines: /scadenz|termine|udienza|agenda|calendario/.test(text),
      drafting: !officialSource && !studioLookup && /scrivi|redigi|prepara|bozza|diffida|messa in mora|lettera|pec|sollecito|contestazione/.test(text),
    };
  }

  var QUICK_FOCUS_RULES = [
    { topic: 'overview_today', label: 'quadro operativo di oggi', keywords: ['oggi cosa dobbiamo fare', 'cosa dobbiamo fare oggi', 'da dove partiamo oggi', 'quadro di oggi', 'situazione di oggi', 'priorita di oggi', 'priorità di oggi'] },
    { topic: 'dashboard', label: 'quadro generale dello studio', keywords: ['panoramica', 'situazione studio', 'quadro generale', 'dashboard'] },
    { topic: 'udienze', label: 'udienze rilevanti', keywords: ['udienza', 'udienze'] },
    { topic: 'agenda', label: 'agenda studio', keywords: ['agenda', 'calendario', 'appuntamento', 'appuntamenti'] },
    { topic: 'scadenze', label: 'scadenze rilevanti', keywords: ['scadenza', 'scadenze', 'termine', 'termini'] },
    { topic: 'fascicoli', label: 'fascicoli rilevanti', keywords: ['fascicolo', 'fascicoli', 'procedimento', 'procedimenti', 'rg'] },
    { topic: 'clienti', label: 'clienti rilevanti', keywords: ['cliente', 'clienti', 'assistito', 'assistiti'] },
    { topic: 'soggetti', label: 'parti e soggetti', keywords: ['soggetto', 'soggetti', 'parte', 'parti', 'difensore', 'codifensore'] },
    { topic: 'documenti', label: 'documenti collegati', keywords: ['documento', 'documenti', 'allegato', 'allegati', 'verbale', 'memoria'] },
    { topic: 'preventivi', label: 'preventivi', keywords: ['preventivo', 'preventivi'] },
    { topic: 'fatture', label: 'fatture e pagamenti', keywords: ['fattura', 'fatture', 'fatturazione', 'parcella', 'parcelle'] },
    { topic: 'pec_firma', label: 'PEC e firma digitale', keywords: ['pec', 'firma', 'firmato', 'p7m', 'token', 'certificato'] },
    { topic: 'sentenze_web', label: 'fonti ufficiali', keywords: ['questione penale', 'questione civile', 'qsp', 'allegato ufficiale', 'ordinanza di rimessione', 'corte di cassazione'] },
    { topic: 'sentenze_web', label: 'ricerca legale aggiornata', keywords: ['sentenza', 'sentenze', 'giurisprudenza', 'cassazione', 'normativa', 'norma', 'legge', 'decreto'] }
  ];

  var FOLLOW_UP_MARKERS = [
    'quelli', 'quelle', 'quello', 'quella', 'quei', 'questi', 'queste',
    'quale dei due', 'quale delle due', 'quale dei tre', 'quale delle tre',
    'le 2 fasi', 'le due fasi',
    'quello prima', 'quella prima',
    'continua', 'vai avanti', 'scaricala', 'aprila', 'fammi vedere', 'mostramela',
    'quella sentenza', 'quel pdf', 'e oggi'
  ];
  var SMALL_TALK_PATTERNS = [
    /^come stai(?: oggi)?[?!.,]*$/,
    /^come va(?: oggi)?[?!.,]*$/,
    /^come procede[?!.,]*$/,
    /^tutto bene[?!.,]*$/,
    /^ci sei[?!.,]*$/
  ];
  var GENERIC_OPERATIONAL_FOLLOW_UP_PATTERNS = [
    /\bprossim[a-z']*\b/,
    /\battivit[a-z']*\b/,
    /\bazione\b/,
    /\bazioni\b/,
    /\badempiment[a-z']*\b/,
    /\bpasso successivo\b/,
    /\bcosa facciamo\b/,
    /\bda dove partiamo\b/
  ];

  function cleanIntentText(value) {
    return String(value || '').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function containsFocusKeyword(text, keyword) {
    var clean = cleanIntentText(text);
    var needle = cleanIntentText(keyword);
    if (!clean || !needle) {
      return false;
    }
    if (needle.indexOf(' ') >= 0) {
      return clean.indexOf(needle) >= 0;
    }
    return new RegExp('(^|[^a-z0-9])' + needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '([^a-z0-9]|$)').test(clean);
  }

  function countIntentWords(value) {
    var clean = cleanIntentText(value);
    return clean ? clean.split(' ').filter(Boolean).length : 0;
  }

  function matchFocusRule(text) {
    var clean = cleanIntentText(text);
    if (!clean) {
      return null;
    }
    for (var index = 0; index < QUICK_FOCUS_RULES.length; index += 1) {
      var rule = QUICK_FOCUS_RULES[index];
      for (var keywordIndex = 0; keywordIndex < rule.keywords.length; keywordIndex += 1) {
        if (containsFocusKeyword(clean, rule.keywords[keywordIndex])) {
          return rule;
        }
      }
    }
    return null;
  }

  function looksLikeSmallTalk(text) {
    var clean = cleanIntentText(text);
    if (!clean) {
      return false;
    }
    return SMALL_TALK_PATTERNS.some(function (pattern) {
      return pattern.test(clean);
    });
  }

  function looksLikeFollowUp(text) {
    var clean = cleanIntentText(text);
    if (!clean) {
      return false;
    }
    if (looksLikeSmallTalk(clean)) {
      return false;
    }
    for (var index = 0; index < FOLLOW_UP_MARKERS.length; index += 1) {
      if (containsFocusKeyword(clean, FOLLOW_UP_MARKERS[index])) {
        return true;
      }
    }
    return false;
  }

  function looksLikeGenericOperationalFollowUp(text) {
    var clean = cleanIntentText(text);
    if (!clean) {
      return false;
    }
    return GENERIC_OPERATIONAL_FOLLOW_UP_PATTERNS.some(function (pattern) {
      return pattern.test(clean);
    });
  }

  function recentFocusRule(history, currentText) {
    var currentClean = cleanIntentText(currentText);
    for (var index = (history || []).length - 1; index >= 0; index -= 1) {
      var entry = history[index] || {};
      var metaTopic = entry.meta && entry.meta.topic ? String(entry.meta.topic) : '';
      if (metaTopic) {
        for (var ruleIndex = 0; ruleIndex < QUICK_FOCUS_RULES.length; ruleIndex += 1) {
          if (QUICK_FOCUS_RULES[ruleIndex].topic === metaTopic) {
            return QUICK_FOCUS_RULES[ruleIndex];
          }
        }
      }
      var content = cleanIntentText(entry.content || '');
      if (!content || content === currentClean) {
        continue;
      }
      var rule = matchFocusRule(content);
      if (rule) {
        return rule;
      }
    }
    return null;
  }

  function buildFocusLabel(rule, question) {
    var clean = cleanIntentText(question);
    if (!rule) {
      return '';
    }
    if (rule.topic === 'overview_today') {
      return 'quadro operativo di oggi';
    }
    if ((rule.topic === 'udienze' || rule.topic === 'agenda') && clean.indexOf('oggi') >= 0) {
      return 'udienze di oggi';
    }
    if ((rule.topic === 'udienze' || rule.topic === 'fascicoli') && clean.indexOf('attiv') >= 0) {
      return 'procedimenti attivi';
    }
    if (rule.topic === 'scadenze' && clean.indexOf('oggi') >= 0) {
      return 'scadenze di oggi';
    }
    return rule.label;
  }

  function resolveConversationFocus(question, history) {
    if (looksLikeSmallTalk(question)) {
      return { topic: '', focusLabel: '', isFollowUp: false };
    }
    var rule = matchFocusRule(question);
    var previousRule = recentFocusRule(history, question);
    var followUp = looksLikeFollowUp(question);
    var resolved = rule;

    if (!resolved && followUp) {
      resolved = previousRule;
    }
    if (!resolved && previousRule && looksLikeGenericOperationalFollowUp(question)) {
      resolved = previousRule;
      followUp = true;
    }
    if (!resolved) {
      return { topic: '', focusLabel: '', isFollowUp: false };
    }
    return {
      topic: resolved.topic,
      focusLabel: buildFocusLabel(resolved, question),
      isFollowUp: followUp
    };
  }

  function thinkingElapsedMs() {
    if (!state.thinking || !state.thinking.startedAt) {
      return 0;
    }
    return Math.max(0, Date.now() - state.thinking.startedAt);
  }

  function formatReflectionDuration(durationMs) {
    var seconds = Math.max(0, Number(durationMs || 0)) / 1000;
    if (seconds < 1) {
      return 'meno di 1 secondo';
    }
    if (seconds < 10) {
      return seconds.toLocaleString('it-IT', {
        minimumFractionDigits: 1,
        maximumFractionDigits: 1,
      }) + ' secondi';
    }
    var roundedSeconds = Math.max(1, Math.round(seconds));
    if (roundedSeconds < 60) {
      return roundedSeconds + ' ' + (roundedSeconds === 1 ? 'secondo' : 'secondi');
    }
    var minutes = Math.floor(roundedSeconds / 60);
    var remainingSeconds = roundedSeconds % 60;
    var minuteLabel = minutes + ' ' + (minutes === 1 ? 'minuto' : 'minuti');
    if (!remainingSeconds) {
      return minuteLabel;
    }
    return minuteLabel + ' e ' + remainingSeconds + ' ' + (remainingSeconds === 1 ? 'secondo' : 'secondi');
  }

  function thinkingStageForElapsed(elapsedMs) {
    var elapsed = Number(elapsedMs || 0);
    if (elapsed >= 9000) {
      return 4;
    }
    if (elapsed >= 5200) {
      return 3;
    }
    if (elapsed >= 2500) {
      return 2;
    }
    if (elapsed >= 900) {
      return 1;
    }
    return 0;
  }

  function thinkingStepSet(question) {
    var profile = queryProfile(question);
    if (profile.drafting) {
      return [
        'Recupero dati studio, cliente e fascicolo autorizzati.',
        'Imposto intestazione, oggetto, fatto, diritto e richieste.',
        'Controllo segnaposto, fonti non pertinenti e dati mancanti.',
        'Impagino la bozza con grassetto, elenchi e separatori leggibili.',
      ];
    }
    if (profile.liveWeb) {
      return [
        'Inquadro richiesta e contesto operativo.',
        'Controllo fonti ufficiali e aggiornamenti disponibili.',
        'Verifico riferimenti, allegati o schede collegate quando presenti.',
        'Ordino risposta, limiti e prossima azione.',
      ];
    }
    if (profile.documents) {
      return [
        'Leggo contesto del fascicolo e documenti autorizzati.',
        'Seleziono i passaggi utili alla domanda.',
        'Distinguo fatti certi, lacune e punti da verificare.',
        'Preparo una risposta leggibile e pronta da usare.',
      ];
    }
    if (profile.deadlines) {
      return [
        'Incrocio agenda, udienze e scadenze.',
        'Controllo date, clienti e procedimenti collegati.',
        'Evidenzio priorità e adempimenti aperti.',
        'Rendo il riepilogo operativo e ordinato.',
      ];
    }
    return [
      'Capisco la richiesta e il contesto della pagina.',
      'Cerco dati interni autorizzati e fonti utili.',
      'Separo dati certi, limiti e passaggi da completare.',
      'Rifinisco la risposta in italiano chiaro.',
    ];
  }

  function buildThinkingNote(question, stage) {
    var profile = queryProfile(question);
    if (stage < 1) {
      return '';
    }
    if (stage === 1) {
      if (profile.drafting) {
        return 'Sto preparando una bozza ordinata: prima recupero i dati reali dello studio e del cliente, poi costruisco la struttura del documento.';
      }
      if (profile.liveWeb) {
        return 'Cerco l’aggiornamento più recente su fonti ufficiali e ti porto una risposta concreta con data, giudice e principio.';
      }
      if (profile.documents) {
        return 'Sto leggendo il contesto utile tra fascicolo, documenti e moduli intelligenti per risponderti in modo concreto.';
      }
      if (profile.deadlines) {
        return 'Sto incrociando scadenze, agenda e stato operativo per darti un riepilogo davvero utilizzabile.';
      }
      return 'Sto preparando una risposta concreta, usando solo il contesto utile per non farti perdere tempo.';
    }

    if (stage >= 3) {
      if (profile.drafting) {
        return 'Sto dando forma finale al documento: testo principale separato da verifiche, note e punti ancora da completare.';
      }
      if (profile.liveWeb) {
        return 'Sto chiudendo il controllo delle evidenze e preparo una risposta con riferimenti leggibili, senza fonti buttate dentro a caso.';
      }
      if (profile.deadlines) {
        return 'Sto chiudendo il riepilogo con date, priorità e prossimi passaggi separati.';
      }
      return 'Sto completando la risposta con un ordine leggibile e senza testo tecnico inutile.';
    }

    if (profile.drafting) {
      return 'Sto controllando che la bozza sia leggibile, con sezioni, elenchi e punti da completare separati dal testo principale.';
    }
    if (profile.liveWeb) {
      return 'Sto verificando i riferimenti più recenti e li sto trasformando in una sintesi utile, con i dettagli che contano davvero.';
    }
    if (profile.documents) {
      return 'Sto selezionando solo i passaggi davvero rilevanti e li sto ordinando in una risposta chiara e pronta da usare.';
    }
    return 'Sto rifinendo la risposta per dartela già ordinata, leggibile e subito spendibile.';
  }

  function renderThinkingSteps(question, stage) {
    var steps = thinkingStepSet(question);
    var activeStage = Math.max(0, Math.min(steps.length, Number(stage || 0)));
    return (
      '<ol class="pct-ai-thinking-steps">' +
        steps.map(function (step, index) {
          var stepNumber = index + 1;
          var stateClass = stepNumber < activeStage
            ? ' is-done'
            : (stepNumber === activeStage ? ' is-active' : '');
          return '<li class="' + stateClass + '"><span>' + escapeHtml(step) + '</span></li>';
        }).join('') +
      '</ol>'
    );
  }

  function buildThinkingBubbleHtmlLegacy(question, stage, elapsed) {
    var suffix = elapsed >= 1400 ? ' · ' + formatReflectionDuration(elapsed) : '';
    var note = buildThinkingNote(question, stage);
    return (
      '<div class="pct-ai-thinking-box">' +
        '<span class="pct-ai-status-pill pct-ai-status-pill--inline">' +
          '<span class="pct-ai-status-pill__dot"></span>' +
          '<span>Sto pensando' + suffix + '</span>' +
        '</span>' +
        (note ? '<div class="pct-ai-thinking-copy">' + escapeHtml(note) + '</div>' : '') +
      '</div>'
    );
  }

  function renderReflectionStatusLegacy(durationMs) {
    setStatusHtml(
      '<span class="pct-ai-status-reflection">' +
        '<i class="bi bi-hourglass-split"></i>' +
        '<span>Riflessione · ' + formatReflectionDuration(durationMs) + '</span>' +
      '</span>',
      'reflection'
    );
  }

  function thinkingProgressLabel(elapsed, phaseMessage) {
    var suffix = elapsed >= 1400 ? ' - ' + formatReflectionDuration(elapsed) : '';
    return (phaseMessage ? 'In elaborazione' : 'Sto pensando') + suffix;
  }

  function buildThinkingBubbleHtml(question, stage, elapsed, phaseMessage) {
    var note = phaseMessage || buildThinkingNote(question, stage);
    var activity = '<span class="pct-ai-status-pill pct-ai-status-pill--inline">' +
      '<span class="pct-ai-status-pill__dot"></span>' +
      '<span>' + escapeHtml(thinkingProgressLabel(elapsed, phaseMessage)) + '</span></span>';
    var copy = note ? '<div class="pct-ai-thinking-copy">' + escapeHtml(note) + '</div>' : '';
    return (
      '<div class="pct-ai-thinking-box">' +
        (phaseMessage ? copy + activity : activity + copy + renderThinkingSteps(question, stage)) +
      '</div>'
    );
  }

  function renderReflectionStatus(durationMs) {
    setStatusHtml(
      '<span class="pct-ai-status-reflection">' +
        '<i class="bi bi-hourglass-split"></i>' +
        '<span>' + (state.thinking && state.thinking.serverProgress ? 'Elaborazione completata: ' : 'Pensiero completato: ') + formatReflectionDuration(durationMs) + '</span>' +
      '</span>',
      'reflection'
    );
  }

  function renderThinkingStatusLegacy() {
    if (!state.thinking || !state.thinking.active || state.thinking.receivedFirstToken || !state.currentBubble) {
      return;
    }

    var elapsed = Number(state.thinking.reflectionDurationMs || thinkingElapsedMs() || 0);
    var suffix = elapsed >= 1400 ? ' · ' + formatReflectionDuration(elapsed) : '';
    setStatusHtml(
      '<span class="pct-ai-status-pill">' +
        '<span class="pct-ai-status-pill__dot"></span>' +
        '<span>Sto pensando' + suffix + '</span>' +
      '</span>',
      'thinking'
    );
  }

  function ensureThinkingNoteLegacy(stage) {
    if (!state.thinking || !state.thinking.active || state.thinking.receivedFirstToken) {
      return;
    }
    var text = buildThinkingNote(state.thinking.question, stage);
    if (!text || !state.currentBubble) {
      return;
    }
    setBubbleContent(state.currentBubble, text);
    scrollBottom();
  }

  function renderThinkingStatus() {
    if (!state.thinking || !state.thinking.active || state.thinking.receivedFirstToken || !state.currentBubble) {
      return;
    }

    var scrollState = captureConversationScroll();
    var followLatest = scrollState && scrollState.followLatest;
    var elapsed = thinkingElapsedMs();
    var stage = Math.max(
      Number(state.thinking.stage || 0),
      thinkingStageForElapsed(elapsed)
    );
    state.thinking.stage = stage;
    if (state.thinking.serverProgress) {
      var activityLabel = state.currentBubble.querySelector('.pct-ai-status-pill > span:last-child');
      var phaseNote = state.currentBubble.querySelector('.pct-ai-thinking-copy');
      if (activityLabel && phaseNote) {
        var nextLabel = thinkingProgressLabel(elapsed, true);
        if (activityLabel.textContent !== nextLabel) activityLabel.textContent = nextLabel;
        var phaseChanged = phaseNote.textContent !== state.thinking.serverProgress;
        if (phaseChanged) phaseNote.textContent = state.thinking.serverProgress;
        if (followLatest && phaseChanged) scrollBottom();
        else if (scrollState && !followLatest) messages.scrollTop = scrollState.top;
        return;
      }
    }
    setBubbleHtml(
      state.currentBubble,
      buildThinkingBubbleHtml(
        state.thinking.question,
        stage,
        elapsed,
        state.thinking.serverProgress
      )
    );
    if (followLatest) scrollBottom();
    else if (scrollState) messages.scrollTop = scrollState.top;
  }

  function ensureThinkingNote(stage) {
    if (!state.thinking || !state.thinking.active || state.thinking.receivedFirstToken) {
      return;
    }
    state.thinking.stage = Number(stage || 0);
    renderThinkingStatus();
  }

  function stopThinkingTimers() {
    if (!state.thinking) {
      return;
    }
    if (state.thinking.statusTimer) {
      window.clearInterval(state.thinking.statusTimer);
      state.thinking.statusTimer = null;
    }
    if (state.thinking.stageOneTimer) {
      window.clearTimeout(state.thinking.stageOneTimer);
      state.thinking.stageOneTimer = null;
    }
    if (state.thinking.stageTwoTimer) {
      window.clearTimeout(state.thinking.stageTwoTimer);
      state.thinking.stageTwoTimer = null;
    }
  }

  function startThinkingFeedback(question) {
    stopThinkingTimers();
    state.thinking = {
      active: true,
      question: String(question || '').trim(),
      startedAt: Date.now(),
      stage: 0,
      receivedFirstToken: false,
      reflectionDurationMs: 0,
      serverProgress: state.freeWebEnabled || publicPageRequestHint(question)
        ? 'Valuto la lettura delle pagine pubbliche indicate.' : '',
      statusTimer: window.setInterval(renderThinkingStatus, 250),
      stageOneTimer: null,
      stageTwoTimer: null,
    };
    setStatus('');
    renderThinkingStatus();
    state.thinking.stageOneTimer = window.setTimeout(function () {
      ensureThinkingNote(1);
    }, 900);
    state.thinking.stageTwoTimer = window.setTimeout(function () {
      ensureThinkingNote(2);
    }, 3200);
  }

  function markThinkingTokenReceived() {
    if (!state.thinking || state.thinking.receivedFirstToken) {
      return;
    }
    var durationMs = thinkingElapsedMs();
    state.thinking.receivedFirstToken = true;
    state.thinking.reflectionDurationMs = durationMs;
    state.thinking.active = false;
    stopThinkingTimers();
    renderReflectionStatus(durationMs);
  }

  function finalizeThinkingFeedbackLegacy(success) {
    if (!state.thinking) {
      return;
    }
    var elapsed = Number(state.thinking.reflectionDurationMs || thinkingElapsedMs() || 0);
    stopThinkingTimers();
    if (success) {
      setStatusHtml(
        '<span class="pct-ai-status-reflection">' +
          '<i class="bi bi-hourglass-split"></i>' +
          '<span>Riflessione · ' + formatReflectionDuration(elapsed) + '</span>' +
        '</span>',
        'reflection'
      );
    }
    state.thinking.active = false;
  }

  function finalizeThinkingFeedback(success) {
    if (!state.thinking) {
      return;
    }
    var elapsed = Number(state.thinking.reflectionDurationMs || thinkingElapsedMs() || 0);
    stopThinkingTimers();
    if (success) {
      renderReflectionStatus(elapsed);
    } else if (statusBar && (statusBar.classList.contains('is-thinking') || statusBar.classList.contains('is-reflection'))) {
      setStatus('');
    }
    state.thinking.active = false;
  }

  function currentFascicoloIdForDraft() {
    var explicit = String(state.fascId || window.pctAiFascicoloId || '').trim();
    if (explicit) {
      return explicit;
    }
    var path = String(
      (widget && widget.dataset && widget.dataset.pagePath) ||
      window.location.pathname ||
      ''
    );
    var match = path.match(/\/fascicoli\/([^/?#]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  }

  function editorImportUrlForDraft() {
    var fascicoloId = currentFascicoloIdForDraft();
    if (!fascicoloId) {
      return '';
    }
    return '/api/v1/ui/fascicoli/' + encodeURIComponent(fascicoloId) + '/editor-ai/importa-bozza';
  }

  function generatedDocumentPayload(payload) {
    if (!payload || !payload.answer) {
      return null;
    }
    var docs = documentsHelper();
    var suggestedTitle = docs && docs.suggestGeneratedTitle
      ? docs.suggestGeneratedTitle({
          title: payload.title || '',
          question: payload.question || '',
          answer: payload.answer || '',
        })
      : 'Documento generato da Lex';

    return {
      title: suggestedTitle,
      question: String(payload.question || '').trim(),
      answer: String(payload.answer || '').trim(),
      citations: Array.isArray(payload.citations) ? payload.citations.filter(Boolean) : [],
      contextLabel: ctx && !ctx.hidden && ctxLabel ? String(ctxLabel.textContent || '').trim() : '',
      exportUrl: widget && widget.dataset ? widget.dataset.exportDocumentUrl || '' : '',
      editorImportUrl: editorImportUrlForDraft(),
      fascicoloId: currentFascicoloIdForDraft(),
    };
  }

  function renderGeneratedDocumentActions(payload) {
    var docs = documentsHelper();
    if (!docs || !docs.buildGeneratedDocumentActions) {
      return '';
    }
    var exportPayload = generatedDocumentPayload(payload);
    if (!exportPayload) {
      return '';
    }
    return docs.buildGeneratedDocumentActions(exportPayload);
  }

  function voicePreferenceKey() {
    return storageKey + ':prefs';
  }

  function loadVoicePreference() {
    try {
      var raw = window.localStorage.getItem(voicePreferenceKey());
      if (!raw) {
        return null;
      }
      return JSON.parse(raw);
    } catch (error) {
      return null;
    }
  }

  function saveVoicePreference() {
    try {
      window.localStorage.setItem(
        voicePreferenceKey(),
        JSON.stringify({
          voiceReplyEnabled: state.voiceReplyEnabled,
          voiceProfileId: state.voiceProfileId,
          voiceQuality: state.voiceQuality,
        })
      );
    } catch (error) {
      return;
    }
  }

  function updateVoiceUi() {
    var voice = voiceHelper();
    var speechSupported = Boolean(voice && voice.supportsSpeech && voice.supportsSpeech());
    var recognitionSupported = Boolean(voice && voice.supportsRecognition && voice.supportsRecognition());

    if (voiceToggleButton) {
      voiceToggleButton.classList.toggle('is-active', state.voiceReplyEnabled && speechSupported);
      voiceToggleButton.disabled = !speechSupported;
      voiceToggleButton.innerHTML = '<i class="bi bi-' + (state.voiceReplyEnabled ? 'volume-up-fill' : 'volume-mute-fill') + '"></i>';
    }

    if (micButton) {
      micButton.disabled = !recognitionSupported;
      micButton.classList.toggle('is-active', state.listening);
      micButton.setAttribute('title', state.listening ? 'Interrompi dettatura' : 'Detta la richiesta a Lex');
      micButton.setAttribute('aria-label', state.listening ? 'Interrompi dettatura' : 'Detta la richiesta a Lex');
      micButton.innerHTML =
        '<i class="bi bi-' + (state.listening ? 'mic-mute-fill' : 'mic-fill') + '"></i>' +
        '<span>' + (state.listening ? 'Ascolto' : 'Microfono') + '</span>';
    }

    if (voiceBadge) {
      if (state.listening && recognitionSupported) {
        voiceBadge.textContent = 'Ascolto attivo';
        voiceBadge.classList.add('is-online');
        voiceBadge.classList.remove('is-offline');
      } else if (speechSupported || recognitionSupported) {
        var speechStatus = voice && voice.getSpeechEngineStatus
          ? voice.getSpeechEngineStatus({ profileId: state.voiceProfileId, quality: state.voiceQuality })
          : null;
        var speechLabel = speechStatus && speechStatus.label ? speechStatus.label : (state.voiceReplyEnabled ? 'Voce attiva' : 'Voce pronta');
        voiceBadge.textContent = state.voiceReplyEnabled ? speechLabel : 'Voce pronta';
        voiceBadge.classList.toggle('is-online', state.voiceReplyEnabled);
        voiceBadge.classList.toggle('is-offline', !state.voiceReplyEnabled);
      } else {
        voiceBadge.textContent = 'Voce non supportata';
        voiceBadge.classList.add('is-offline');
        voiceBadge.classList.remove('is-online');
      }
    }
  }

  function updateFreeWebUi() {
    if (!freeWebButton) {
      return;
    }
    freeWebButton.classList.toggle('is-active', Boolean(state.freeWebEnabled));
    freeWebButton.setAttribute('aria-pressed', state.freeWebEnabled ? 'true' : 'false');
    freeWebButton.setAttribute('title', state.freeWebEnabled ? 'Disattiva la ricerca sulle pagine web pubbliche' : 'Cerca anche sulle pagine web pubbliche');
    freeWebButton.setAttribute('aria-label', state.freeWebEnabled ? 'Disattiva la ricerca sulle pagine web pubbliche' : 'Cerca anche sulle pagine web pubbliche');
    freeWebButton.innerHTML =
      '<i class="bi bi-globe' + (state.freeWebEnabled ? '-americas' : '2') + '"></i>' +
      '<span>' + (state.freeWebEnabled ? 'Web pubblico attivo' : 'Cerca sul web') + '</span>';
  }

  function setFreeWebEnabled(enabled, options) {
    state.freeWebEnabled = Boolean(enabled);
    updateFreeWebUi();
    if (!(options && options.silent)) {
      setStatus(state.freeWebEnabled ? 'Ricerca sulle pagine web pubbliche attiva per le prossime domande.' : 'Ricerca sulle pagine web pubbliche disattivata.');
    }
  }

  // Solo presentazione: il server risolve l'intento e i permessi autonomamente.
  function publicPageRequestHint(question) {
    var value = String(question || '').toLowerCase();
    if (!/https?:\/\/[^\s<>]+/.test(value)) return false;
    value = value.replace(/https?:\/\/[^\s<>]+/g, ' ');
    return /\b(leggi|leggere|confronta|confrontare|esamina|analizza|recupera)\b/.test(value)
      && /\b(pagin[ae]|sit[oi]|url|link|font[ei])\b/.test(value)
      && (/\b(pubblic(?:o|a|i|he)|web)\b/.test(value) || /\bnon\s+usare\s+(i\s+)?dati\s+dello\s+studio\b/.test(value));
  }

  function sanitizeSpeechText(value) {
    return String(value || '')
      .replace(/```[\s\S]*?```/g, ' ')
      .replace(/`([^`]+)`/g, '$1')
      .replace(/\*\*(.*?)\*\*/g, '$1')
      .replace(/[_#>*-]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function speakAnswer(value) {
    var voice = voiceHelper();
    if (!state.voiceReplyEnabled || !voice || !voice.supportsSpeech || !voice.supportsSpeech()) {
      return;
    }
    var clean = sanitizeSpeechText(value);
    if (!clean) {
      return;
    }
    voice.speak(clean, {
      lang: 'it-IT',
      rate: 0.93,
      pitch: 1.08,
      volume: 0.98,
      preferFemale: true,
      profileId: state.voiceProfileId || 'lex-it-professional',
      quality: state.voiceQuality || 'balanced',
      mode: clean.length > 1800 ? 'summary' : 'citations_light',
      legalNormalization: true,
      maxAutoReadChars: 1800,
      maxChunkChars: 280,
    });
  }

  function renderCompanionHelp(outdated) {
    if (!browserBridge() || !bridgeConfig) {
      return '<div class="text-danger">Servizio locale non raggiungibile su questo dispositivo.</div>';
    }
    var help = browserBridge().companionHelp(bridgeConfig, { outdated: outdated });
    return (
      '<div class="text-danger fw-semibold mb-2">' + escapeHtml(help.title || 'Servizio locale del dispositivo non disponibile') + '</div>' +
      '<div class="small text-muted">' + escapeHtml(help.body || '') + '</div>' +
      (help.actionUrl
        ? '<div class="mt-3"><a class="btn btn-sm btn-outline-primary" href="' + escapeHtml(help.actionUrl) + '" target="_blank" rel="noreferrer">' +
            '<i class="bi bi-box-arrow-up-right me-2"></i>' + escapeHtml(help.actionLabel || 'Apri istruzioni') +
          '</a></div>'
        : '')
    );
  }

  function isCompanionTransportError(error) {
    var message = String((error && error.message) || '').toLowerCase();
    var status = Number(error && error.httpStatus || 0);
    if (!status) {
      return true;
    }
    return (
      message.indexOf('failed to fetch') >= 0 ||
      message.indexOf('networkerror') >= 0 ||
      message.indexOf('load failed') >= 0 ||
      message.indexOf('network request failed') >= 0
    );
  }

  function renderCompanionRuntimeHelp(error) {
    var message = escapeHtml((error && error.message) || 'Il servizio locale del dispositivo ha rifiutato la richiesta AI.');
    return (
      '<div class="text-warning fw-semibold mb-2">Servizio locale del dispositivo raggiunto, ma la richiesta non e\' andata a buon fine</div>' +
      '<div class="small text-muted">Lex e\' riuscito a contattare il Local Signer su questo dispositivo, ma il motore locale ha restituito un errore operativo.</div>' +
      '<div class="small mt-2"><code>' + message + '</code></div>'
    );
  }

  function renderServerPreparationHelp(error) {
    var authProblem = Number(error && error.httpStatus || 0) === 401 || Number(error && error.httpStatus || 0) === 403;
    var message = escapeHtml((error && error.message) || 'Il server IUSENTRA non e\' riuscito a preparare il contesto della richiesta.');
    return (
      '<div class="text-danger fw-semibold mb-2">' + (authProblem ? 'Sessione scaduta o non autorizzata' : 'Preparazione richiesta non riuscita') + '</div>' +
      '<div class="small text-muted">' + (
        authProblem
          ? 'Ricarica la pagina ed effettua nuovamente l\'accesso a IUSENTRA prima di chiedere una risposta a Lex.'
          : 'Lex non e\' riuscito a preparare il contesto sul server IUSENTRA prima di interrogare il servizio locale del dispositivo.'
      ) + '</div>' +
      '<div class="small mt-2"><code>' + message + '</code></div>'
    );
  }

  function renderReferenceLabel(referenceLabel) {
    var text = String(referenceLabel || '').trim();
    if (!text) {
      return '';
    }
    return '<div class="pct-ai-reference">Riferimento: ' + escapeHtml(text) + '</div>';
  }

  function stripArtificialPlaceholders(answer) {
    return String(answer || '')
      .replace(/\[(?:inserisci|specifica(?:re)?|esempio|ambito di ricerca)[^\]]*\]/gi, ' ')
      .replace(/\s+\n/g, '\n')
      .replace(/\n\s+/g, '\n')
      .replace(/[ \t]{2,}/g, ' ');
  }

  function shouldStripGreetingForQuestion(question) {
    var clean = cleanIntentText(question);
    if (!clean) {
      return true;
    }
    return !/^(ciao|salve|buongiorno|buonasera|buon pomeriggio|grazie|grazie mille|ti ringrazio|ok|va bene|perfetto|ottimo|bene|a domani|a dopo|ci aggiorniamo|buona giornata|buona serata|buon lavoro|buona notte)\b/.test(clean);
  }

  function stripLexGreeting(answer, question) {
    var clean = String(answer || '').trim();
    if (!clean || !shouldStripGreetingForQuestion(question)) {
      return clean;
    }
    return clean.replace(/^(?:(?:ciao,\s*sono lex\.?)|(?:ciao\.?)|(?:buongiorno\.?)|(?:buonasera\.?)|(?:buon pomeriggio\.?)|(?:salve\.?))\s+/i, '').trim();
  }

  function collapseLeadingDuplicateSentence(answer, openingLine) {
    var clean = String(answer || '').trim();
    var expected = String(openingLine || '').trim();
    if (expected) {
      var duplicatedOpening = new RegExp('^' + expected.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s+' + expected.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(\\s+|$)', 'i');
      clean = clean.replace(duplicatedOpening, expected + ' ').trim();
    }
    return clean.replace(/^([^.!?\n]{6,180}[.!?])\s+\1(\s+|$)/i, '$1 ').trim();
  }

  function stripMetaResponseScaffolding(answer) {
    var clean = String(answer || '').trim();
    if (!clean) {
      return '';
    }
    clean = clean
      .replace(/^ok,\s*ecco una risposta[^\n]*\n*/i, '')
      .replace(/^ok,\s*ho capito\.[^\n]*\n*/i, '')
      .replace(/^risposta:\s*/i, '')
      .replace(/^\(a questo punto,[\s\S]*?\)\s*/i, '')
      .replace(/^motivazione:\s*/i, '')
      .replace(/spero che questa risposta sia adatta[^\n]*$/i, '')
      .replace(/applica immediatamente l'input fornito[^\n]*$/i, '')
      .replace(/---\s*motivazione:[\s\S]*$/i, '')
      .trim();
    return clean;
  }

  function replaceUnverifiedCaseLawExamples(answer, options) {
    var clean = String(answer || '').trim();
    var question = cleanIntentText(options && options.question || '');
    var isCaseLawQuestion = /sentenz|giurisprudenza|pronunc|cassazione|tribunale|corte d['’]appello/.test(question);
    var looksSpecificReference = /(cassazione|tribunale|corte d['’]appello)[^.\n]{0,100}(sent\.?\s*n\.?\s*\d+\/\d{4}|n\.?\s*\d+\/\d{4})/i.test(clean);
    var admitsExamples = /\besempi\b|\besemplificativ[oi]\b/i.test(clean);
    if ((options && options.legalReferenceGuardActive) && looksSpecificReference) {
      return 'Non ho ancora una pronuncia verificata da citare con numero e PDF. Posso cercare una pronuncia reale e riportarti il link corretto.';
    }
    if (isCaseLawQuestion && looksSpecificReference && admitsExamples) {
      return 'Non ho ancora una pronuncia verificata da citare con numero e PDF. Posso cercare una pronuncia reale e riportarti il link corretto.';
    }
    return clean;
  }

  function isDirectGuardAnswer(answer) {
    var clean = String(answer || '').trim().toLowerCase();
    if (!clean) {
      return false;
    }
    return clean.indexOf("quel riferimento non e' ancora verificato") === 0 ||
      clean.indexOf("non vedo ancora un pdf ufficiale diretto") === 0 ||
      clean.indexOf("non ho ancora una pronuncia verificata") === 0;
  }

  function sanitizeLexAnswer(answer, options) {
    var original = String(answer || '').replace(/\r/g, '').trim();
    if (!original) {
      return '';
    }
    var clean = normalizeLegalDraftLayout(stripArtificialPlaceholders(original));
    clean = stripMetaResponseScaffolding(clean);
    clean = normalizeLegalDraftLayout(clean);
    clean = stripLexGreeting(clean, options && options.question || '');
    clean = collapseLeadingDuplicateSentence(clean, options && options.openingLine || '');
    clean = replaceUnverifiedCaseLawExamples(clean, options || {});
    clean = clean.replace(/\n{3,}/g, '\n\n').trim();
    return clean || original;
  }

  function normalizeAssistantPayload(payload, options) {
    var normalized = Object.assign({}, payload || {});
    normalized.disableExports = Boolean(normalized.disableExports || normalized.disable_exports);
    if (Object.prototype.hasOwnProperty.call(normalized, 'reference_label') && !Object.prototype.hasOwnProperty.call(normalized, 'referenceLabel')) {
      normalized.referenceLabel = normalized.reference_label;
    }
    if (Object.prototype.hasOwnProperty.call(normalized, 'confidence_label') && !Object.prototype.hasOwnProperty.call(normalized, 'confidenceLabel')) {
      normalized.confidenceLabel = normalized.confidence_label;
    }
    if (Object.prototype.hasOwnProperty.call(normalized, 'confidence_reason') && !Object.prototype.hasOwnProperty.call(normalized, 'confidenceReason')) {
      normalized.confidenceReason = normalized.confidence_reason;
    }
    normalized.answer = sanitizeLexAnswer(normalized.answer || '', options || {});
    if (isDirectGuardAnswer(normalized.answer)) {
      normalized.referenceLabel = '';
      normalized.disableExports = true;
    }
    return normalized;
  }

  function buildAnswerHtml(payload, options) {
    var answer = payload && payload.answer ? renderMarkdown(payload.answer) : '<p>Nessuna risposta disponibile.</p>';
    var includeExports = !(options && options.includeExports === false)
      && !(payload && (payload.disableExports || payload.disable_exports));
    var unifiedRenderer = renderLexMessageRenderer(payload);
    var unifiedTop = renderLexMessageRenderer(payload, 'top');
    if (unifiedRenderer || unifiedTop) {
      return (
        renderReferenceLabel(payload && payload.referenceLabel) +
        unifiedTop +
        answer +
        renderConfidence(payload) +
        unifiedRenderer +
        (includeExports ? renderGeneratedDocumentActions(payload || {}) : '')
      );
    }
    return (
      renderReferenceLabel(payload && payload.referenceLabel) +
      answer +
      renderConfidence(payload) +
      renderWarnings(payload) +
      renderSources(payload) +
      renderActionPills(payload) +
      (includeExports ? renderGeneratedDocumentActions(payload || {}) : '')
    );
  }

  function setAnswerPayload(element, payload) {
    var safePayload = payload || {};
    var exportPayload = generatedDocumentPayload(safePayload);
    if (element) {
      element._generatedDocument = exportPayload;
    }
    setBubbleHtml(element, buildAnswerHtml(safePayload, { includeExports: true }));
  }

  function defaultIntroMarkup() {
    return (
      '<div class="pct-ai-msg pct-ai-msg--assistant">' +
        assistantAvatarMarkup() +
        '<div class="pct-ai-bubble">' +
          '<p class="mb-0">Ciao, sono Lex.</p>' +
        '</div>' +
      '</div>'
    );
  }

  function generateSessionId() {
    return 'lex-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
  }

  function sessionStorageKey() {
    return storageKey + SESSION_STORAGE_SUFFIX;
  }

  function trimHistory() {
    if (state.history.length > HISTORY_LIMIT) {
      state.history = state.history.slice(-HISTORY_LIMIT);
    }
  }

  function conversationContextLabel() {
    return ctx && !ctx.hidden && ctxLabel ? String(ctxLabel.textContent || '').trim() : '';
  }

  function cleanRoutePath(path) {
    var route = String(path || '').replace(/\/+$/, '') || '/';
    route = route.toLowerCase();
    if (route === '/app-v2') {
      return '/';
    }
    if (route.indexOf('/app-v2/') === 0) {
      return route.slice('/app-v2'.length) || '/';
    }
    return route;
  }

  function contextLabelForKey(contextKey, path) {
    var key = String(contextKey || '').trim().toLowerCase();
    var route = cleanRoutePath(path || (widget && widget.dataset ? widget.dataset.pagePath : '') || window.location.pathname);
    var labels = {
      'panoramica': 'Contesto panoramica',
      'regia-operativa': 'Contesto regia operativa',
      'ricerca-studio': 'Contesto ricerca studio',
      'agenda': 'Contesto agenda',
      'agenda-appuntamento': 'Contesto appuntamento',
      'fascicoli': 'Contesto fascicoli',
      'fascicolo': 'Contesto fascicolo attivo',
      'fascicolo-dettaglio': 'Contesto fascicolo attivo',
      'fascicolo-form': 'Contesto fascicolo',
      'cartella-cliente': 'Contesto cartella cliente',
      'anagrafiche': 'Contesto anagrafiche',
      'clienti': 'Contesto clienti',
      'clienti-nuovo': 'Contesto anagrafiche',
      'soggetti': 'Contesto soggetti',
      'email-pec': 'Contesto PEC',
      'comunicazioni': 'Contesto comunicazioni',
      'messaggi': 'Contesto messaggi',
      'nuovo-messaggio': 'Contesto invio messaggio',
      'scadenziario': 'Contesto scadenziario',
      'scadenza-form': 'Contesto scadenza',
      'preparazione-udienza': 'Contesto preparazione udienza',
      'telematico': 'Contesto telematico',
      'telematico-polisweb': 'Contesto PolisWeb / PST',
      'telematico-pdp': 'Contesto PDP Penale',
      'telematico-pat': 'Contesto PAT Amministrativo',
      'telematico-ptt': 'Contesto PTT Tributario',
      'telematico-tribunali': 'Contesto Tribunali / PEC',
      'telematico-checklist': 'Contesto checklist deposito',
      'telematico-firma': 'Contesto firma digitale',
    };
    if (labels[key]) {
      return labels[key];
    }
    if (route.indexOf('/fascicoli') === 0) return 'Contesto fascicoli';
    if (route.indexOf('/clienti') === 0 || route.indexOf('/soggetti') === 0) return 'Contesto anagrafiche';
    if (route === '/email' || route.indexOf('/messaggi') === 0) return 'Contesto comunicazioni';
    if (route.indexOf('/agenda') === 0) return 'Contesto agenda';
    if (route.indexOf('/scadenziario') === 0) return 'Contesto scadenziario';
    if (route.indexOf('/wizard-pro') === 0) return 'Contesto preparazione udienza';
    if (route === '/telematico' || route === '/telematici' || route === '/polisweb' || route === '/pdp' || route === '/pat' || route === '/sigit' || route === '/ptt' || route === '/tribunali' || route === '/deposito/checklist' || route === '/guida/firma-digitale') {
      return 'Contesto telematico';
    }
    if (route === '/global-search' || route === '/ricerca-studio') return 'Contesto ricerca studio';
    if (route === '/workspace-intelligente' || route.indexOf('/regia-operativa') === 0) return 'Contesto regia operativa';
    return 'Contesto pagina corrente';
  }

  function readExternalLexContext() {
    var external = window.IUSENTRA_LEX_CONTEXT;
    if (external && typeof external === 'object') {
      return external;
    }
    return null;
  }

  function pickContextValue() {
    for (var index = 0; index < arguments.length; index += 1) {
      var value = arguments[index];
      if (value === undefined || value === null) {
        continue;
      }
      if (Array.isArray(value)) {
        if (value.length) {
          return value;
        }
        continue;
      }
      var clean = String(value || '').trim();
      if (clean) {
        return clean;
      }
    }
    return '';
  }

  function activeContextTypeFor(contextKey, pagePath) {
    var haystack = (String(contextKey || '') + ' ' + String(pagePath || '')).toLowerCase();
    if (haystack.indexOf('/email/messaggio/') >= 0 || haystack.indexOf('email-pec') >= 0 || haystack.indexOf('pec') >= 0) {
      return 'pec';
    }
    if (haystack.indexOf('/template-atti') >= 0 || haystack.indexOf('template-atti') >= 0 || haystack.indexOf('template_act') >= 0) {
      return 'template_act';
    }
    if (haystack.indexOf('/email-ordinaria/messaggio/') >= 0 || haystack.indexOf('ordinaria') >= 0) {
      return 'email';
    }
    if (haystack.indexOf('document') >= 0 || haystack.indexOf('/documenti/') >= 0) {
      return 'document';
    }
    if (haystack.indexOf('fascicol') >= 0 || haystack.indexOf('/fascicoli/') >= 0) {
      return 'case';
    }
    if (haystack.indexOf('client') >= 0 || haystack.indexOf('/clienti/') >= 0) {
      return 'client';
    }
    return 'global';
  }

  function activeContextFromPath(context, pagePath) {
    var path = String(pagePath || '').trim();
    if (!path) {
      return context;
    }
    var match = path.match(/\/fascicoli\/([^/?#]+)/);
    if (match && !context.case_id) {
      context.case_id = decodeURIComponent(match[1]);
      context.context_type = context.context_type || 'case';
    }
    match = path.match(/\/clienti\/([^/?#]+)/);
    if (match && !context.client_id) {
      context.client_id = decodeURIComponent(match[1]);
      context.context_type = context.context_type || 'client';
    }
    match = path.match(/\/email\/messaggio\/([^/?#]+)/);
    if (match && !context.pec_id) {
      context.pec_id = decodeURIComponent(match[1]);
      context.context_type = 'pec';
    }
    match = path.match(/\/template-atti\/compila\/([^/?#]+)/);
    if (match && !context.model_code) {
      context.model_code = decodeURIComponent(match[1]);
      context.context_type = 'template_act';
    }
    if (path.indexOf('/template-atti') === 0) {
      context.context_type = context.context_type || 'template_act';
    }
    match = path.match(/\/documenti\/([^/?#]+)\/editor/);
    if (match && !context.document_id) {
      context.document_id = decodeURIComponent(match[1]);
      context.context_type = context.context_type || 'document';
    }
    return context;
  }

  function normalizeLexActiveContext(config, contextKey, pagePath) {
    config = config && typeof config === 'object' ? config : {};
    var raw = config.activeContext && typeof config.activeContext === 'object'
      ? config.activeContext
      : (config.active_context && typeof config.active_context === 'object' ? config.active_context : {});
    var permissionsScope = pickContextValue(raw.permissions_scope, raw.permissionsScope, config.permissions_scope, config.permissionsScope);
    var context = {
      context_type: pickContextValue(raw.context_type, raw.contextType, config.contextType, config.lexContextType) ||
        activeContextTypeFor(contextKey, pagePath),
      case_id: pickContextValue(raw.case_id, raw.caseId, config.caseId, config.lexCaseId, config.fascicoloId),
      client_id: pickContextValue(raw.client_id, raw.clientId, config.clientId, config.lexClientId, config.clienteId),
      pec_id: pickContextValue(raw.pec_id, raw.pecId, config.pecId, config.lexPecId, config.emailId),
      document_id: pickContextValue(raw.document_id, raw.documentId, config.documentId, config.lexDocumentId),
      model_code: pickContextValue(raw.model_code, raw.modelCode, config.modelCode, config.lexModelCode),
      linked_case_id: pickContextValue(raw.linked_case_id, raw.linkedCaseId, config.linkedCaseId, config.lexLinkedCaseId),
      linked_client_id: pickContextValue(raw.linked_client_id, raw.linkedClientId, config.linkedClientId, config.lexLinkedClientId),
      user_id: pickContextValue(raw.user_id, raw.userId, config.userId, config.lexUserId),
      permissions_scope: Array.isArray(permissionsScope)
        ? permissionsScope
        : String(permissionsScope || '').split(',').map(function (item) { return item.trim(); }).filter(Boolean),
      page_context: String(contextKey || '').trim(),
      page_path: String(pagePath || '').trim(),
      label: pickContextValue(raw.label, raw.context_label, config.contextLabel, config.label),
    };
    activeContextFromPath(context, pagePath);
    Object.keys(context).forEach(function (key) {
      if (context[key] === '' || (Array.isArray(context[key]) && !context[key].length)) {
        delete context[key];
      }
    });
    if (!context.context_type) {
      context.context_type = 'global';
    }
    return context;
  }

  function applyLexPageContext(config, options) {
    config = config && typeof config === 'object' ? config : {};
    options = options || {};
    var contextKey = String(config.context || '').trim();
    var pagePath = String(config.pagePath || (widget && widget.dataset ? widget.dataset.pagePath : '') || window.location.pathname || '').trim();
    var label = String(config.contextLabel || config.label || '').trim() || contextLabelForKey(contextKey, pagePath);
    var previous = state.pageContext && state.pageContext.context + '|' + state.pageContext.label + '|' + state.pageContext.pagePath;
    state.pageContext = {
      context: contextKey || cleanRoutePath(pagePath).replace(/^\//, '') || 'pagina',
      label: label,
      pagePath: pagePath,
      mode: String(config.mode || '').trim(),
    };
    state.activeContext = normalizeLexActiveContext(config, state.pageContext.context, pagePath);
    if (widget && widget.dataset) {
      widget.dataset.lexContext = state.pageContext.context;
      widget.dataset.pagePath = state.pageContext.pagePath;
    }
    if (ctx && ctxLabel && label) {
      ctx.hidden = false;
      ctxLabel.textContent = label;
      ctx.classList.toggle('pct-ai-ctx--overview', label === 'Contesto panoramica');
    }
    if (previous && previous !== state.pageContext.context + '|' + state.pageContext.label + '|' + state.pageContext.pagePath) {
      state.contextWarmStarted = false;
      state.contextPrimed = false;
    }
    saveConversationMemory();
    if (options.open) {
      setOpen(true);
    }
  }

  function currentPageContextPayload() {
    var context = state.pageContext || {};
    return {
      context_label: conversationContextLabel(),
      page_context: String(context.context || ''),
      page_path: String(context.pagePath || (widget && widget.dataset ? widget.dataset.pagePath : '') || window.location.pathname || ''),
    };
  }

  function currentActiveContextPayload() {
    if (state.activeContext && typeof state.activeContext === 'object') {
      return Object.assign({}, state.activeContext);
    }
    var pageContext = state.pageContext || {};
    return normalizeLexActiveContext({}, pageContext.context || '', pageContext.pagePath || window.location.pathname || '');
  }

  function saveConversationMemory() {
    try {
      if (!window.sessionStorage) {
        return;
      }
      trimHistory();
      if (!state.history.length && !state.attachments.length) {
        window.sessionStorage.removeItem(sessionStorageKey());
        return;
      }
      if (!state.sessionId) {
        state.sessionId = generateSessionId();
      }
      window.sessionStorage.setItem(
        sessionStorageKey(),
        JSON.stringify({
          sessionId: state.sessionId,
          fascId: state.fascId || '',
          contextLabel: conversationContextLabel(),
          pageContext: state.pageContext || null,
          activeContext: state.activeContext || null,
          history: state.history.slice(-HISTORY_LIMIT),
          attachments: state.attachments.filter(function (item) { return !item.archive_only; }).slice(0, 4),
          savedAt: new Date().toISOString(),
        })
      );
    } catch (error) {
      return;
    }
  }

  function restoreConversationMemory() {
    try {
      if (!window.sessionStorage) {
        return false;
      }
      var raw = window.sessionStorage.getItem(sessionStorageKey());
      if (!raw) {
        return false;
      }
      var parsed = JSON.parse(raw);
      state.sessionId = parsed && parsed.sessionId ? String(parsed.sessionId) : generateSessionId();
      state.history = Array.isArray(parsed && parsed.history) ? parsed.history.slice(-HISTORY_LIMIT) : [];
      state.attachments = Array.isArray(parsed && parsed.attachments) ? parsed.attachments.slice(0, 4) : [];
      if (!state.fascId && parsed && parsed.fascId) {
        state.fascId = String(parsed.fascId);
      }
      if (!state.fascId && parsed && parsed.contextLabel && ctx && ctxLabel) {
        ctx.hidden = false;
        ctxLabel.textContent = String(parsed.contextLabel);
        ctx.classList.toggle('pct-ai-ctx--overview', String(parsed.contextLabel) === 'Contesto panoramica');
      }
      if (parsed && parsed.pageContext && typeof parsed.pageContext === 'object') {
        state.pageContext = parsed.pageContext;
      }
      if (parsed && parsed.activeContext && typeof parsed.activeContext === 'object') {
        state.activeContext = parsed.activeContext;
      }
      return Boolean(state.history.length || state.attachments.length);
    } catch (error) {
      try {
        window.sessionStorage.removeItem(sessionStorageKey());
      } catch (_cleanupError) {
        return false;
      }
      return false;
    }
  }

  function publicAnswerMemory(payload) {
    if (!payload || (payload.source_mode !== 'free_web' && !payload.public_web_synthesis)) {
      return null;
    }
    // Solo il risultato pubblico mostrato: mai contesto studio o prompt del modello.
    return {
      source_mode: 'free_web',
      sources: Array.isArray(payload.sources) ? payload.sources.slice(0, 8) : [],
      citations: Array.isArray(payload.citations) ? payload.citations.slice(0, 8) : [],
      warnings: Array.isArray(payload.warnings) ? payload.warnings.slice(0, 16) : [],
      public_web_visits: Array.isArray(payload.public_web_visits) ? payload.public_web_visits.slice(0, 8) : [],
      disable_exports: Boolean(payload.disable_exports || payload.disableExports),
      public_web_synthesis: { status: payload.public_web_synthesis && payload.public_web_synthesis.status || '' },
    };
  }

  // Conserva soltanto le scelte di catalogo già mostrate, mai comandi di scrittura o contesto interno.
  function modelChoicesMemory(payload) {
    var unified = unifiedChatPayload(payload);
    var blocks = unified && Array.isArray(unified.renderer_blocks) ? unified.renderer_blocks : [];
    var choices = [];
    blocks.forEach(function (block) {
      if (!block || block.type !== 'actions' || block.title !== 'Scegli il modello da produrre') return;
      (Array.isArray(block.items) ? block.items : []).forEach(function (item) {
        var href = String(item && item.href || '');
        var label = String(item && item.label || '').trim().slice(0, 200);
        if (choices.length >= 6 || !label || !/^\/template-atti\/compila\/[A-Za-z0-9_\-]+$/.test(href)) return;
        if (!choices.some(function (choice) { return choice.href === href; })) {
          choices.push({ label: label, href: href });
        }
      });
    });
    return choices;
  }

  function documentToolUrl(href) {
    return /^\/strumenti-legali\/\?tool=(?:impronta_documenti|confronta_testi|ocr_documento_word)$/.test(href);
  }

  function documentToolMemory(payload) {
    var unified = unifiedChatPayload(payload);
    var blocks = unified && Array.isArray(unified.renderer_blocks) ? unified.renderer_blocks : [];
    var block = blocks.find(function (item) { return item && item.type === 'actions' && item.title === 'Strumento documentale'; });
    var action = block && Array.isArray(block.items) && block.items.find(function (item) {
      return item && item.kind === 'document_tool' && typeof item.href === 'string' && documentToolUrl(item.href)
        && typeof item.label === 'string' && item.label.trim();
    });
    return action ? { kind: 'document_tool', href: action.href, label: action.label.trim().slice(0, 200) } : null;
  }

  function answerStateMemory(payload) {
    var memory = {
      model_choices: modelChoicesMemory(payload),
      document_tool: documentToolMemory(payload),
      confidence: payload.confidence,
      confidence_label: String(payload.confidenceLabel || payload.confidence_label || ''),
      confidence_reason: String(payload.confidenceReason || payload.confidence_reason || ''),
      sources: Array.isArray(payload.sources) ? payload.sources.slice(0, 12) : [],
      citations: Array.isArray(payload.citations) ? payload.citations.slice(0, 12) : [],
      warnings: Array.isArray(payload.warnings) ? payload.warnings.slice(0, 16) : [],
      disable_exports: Boolean(payload.disable_exports || payload.disableExports),
    };
    if (typeof payload.riferimento_sentenza === 'string') {
      memory.riferimento_sentenza = payload.riferimento_sentenza.slice(0, 300);
    }
    var queryPage = payload.metadata && payload.metadata.query_page;
    if (queryPage && queryPage.has_more && typeof queryPage.continuation === 'string') {
      memory.query_continuation = queryPage.continuation.slice(0, 8192);
      memory.query_domain = ['legal_notifications', 'agenda', 'deadlines'].indexOf(queryPage.domain) >= 0 ? queryPage.domain : 'pec';
    }
    return memory;
  }

  function conversationEntryPayload(entry) {
    var payload = Object.assign({}, entry.meta && (entry.meta.publicAnswer || entry.meta.answerState) || {}, {
      answer: entry.content || '',
      referenceLabel: entry.meta && entry.meta.referenceLabel ? entry.meta.referenceLabel : '',
    });
    var choices = modelChoicesMemory({ lex_unified_chat: { renderer_blocks: [{
      type: 'actions', title: 'Scegli il modello da produrre', items: payload.model_choices,
    }] } });
    if (choices.length) {
      payload.lex_unified_chat = { engine: 'Lex Template Atti', renderer_blocks: [{
        type: 'actions', title: 'Scegli il modello da produrre', items: choices,
      }] };
    }
    var documentTool = payload.document_tool;
    if (documentTool && documentTool.kind === 'document_tool' && documentToolUrl(documentTool.href)) {
      payload.lex_unified_chat = { engine: 'Strumenti legali', renderer_blocks: [{
        type: 'actions', title: 'Strumento documentale', items: [documentTool],
      }] };
    }
    if (payload.query_continuation) {
      var nextQueryPrompt = { legal_notifications: 'Mostra altre notificazioni', agenda: 'Mostra altri appuntamenti', deadlines: 'Mostra altre scadenze' }[payload.query_domain] || 'Mostra altre PEC';
      payload.lex_unified_chat = {
        renderer_blocks: [{ type: 'actions', title: 'Risultati della consultazione', items: [{
          key: 'query_next_page', label: nextQueryPrompt, prompt: nextQueryPrompt,
          icon: 'chevron-down', query_continuation: payload.query_continuation,
        }] }],
      };
    }
    if (entry.meta && entry.meta.requestFailed) {
      payload.disable_exports = true;
      if (!Array.isArray(payload.warnings) || !payload.warnings.length) {
        payload.warnings = ['La richiesta non è stata completata.'];
      }
    }
    return payload;
  }

  function renderConversation() {
    if (!messages) {
      return;
    }
    messages.innerHTML = '';
    if (!state.history.length) {
      messages.innerHTML = defaultIntroMarkup();
      scrollBottom();
      return;
    }
    state.history.forEach(function (entry) {
      var role = entry.role === 'user' ? 'user' : 'assistant';
      var bubble = appendMessage(role, entry.content || '');
      if (role === 'assistant' && bubble) {
        setBubbleHtml(
          bubble,
          buildAnswerHtml(
            conversationEntryPayload(entry),
            { includeExports: false }
          )
        );
      }
    });
  }

  function clearHistory() {
    finalizeThinkingFeedback(false);
    state.sessionId = generateSessionId();
    state.history = [];
    state.currentBubble = null;
    state.pendingFocus = null;
    state.attachments = [];
    attachmentOriginals.clear();
    state.contextWarmStarted = false;
    state.contextPrimed = false;
    renderConversation();
    renderAttachments();
    saveConversationMemory();
    setStatus('Nuova sessione pronta.');
  }

  function renderAttachments() {
    var docs = documentsHelper();
    if (!docs || !attachmentsShelf) {
      return;
    }
    docs.renderAttachmentShelf(attachmentsShelf, state.attachments);
  }

  function removeAttachment(attachmentId) {
    attachmentOriginals.delete(String(attachmentId || ''));
    state.attachments = state.attachments.filter(function (item) {
      return String(item.id || '') !== String(attachmentId || '');
    });
    renderAttachments();
    saveConversationMemory();
    setStatus(state.attachments.length ? 'Documento rimosso dal contesto di Lex.' : 'Nessun documento caricato al momento.');
  }

  function apriAnteprimaCalendario(attachmentId) {
    var originale = attachmentOriginals.get(attachmentId);
    if (!originale || !/\.ics$/i.test(originale.file.name)) {
      setStatus('Il file ICS non è più disponibile. Allegalo di nuovo.');
      return;
    }
    var form = document.createElement('form');
    form.method = 'POST';
    form.action = '/agenda/importa';
    form.enctype = 'multipart/form-data';
    form.hidden = true;
    var file = document.createElement('input');
    file.type = 'file';
    file.name = 'file_ics';
    var transfer = new DataTransfer();
    transfer.items.add(originale.file);
    file.files = transfer.files;
    form.append(file);
    var token = document.querySelector('meta[name="csrf-token"]');
    var tokenCampo = document.querySelector('input[name="_csrf_token"]');
    [
      ['fase', 'upload'], ['modalita_import', 'file'], ['sorgente', 'generico'],
      ['_csrf_token', token ? token.content : (tokenCampo ? tokenCampo.value : '')]
    ].forEach(function (campo) {
      var input = document.createElement('input');
      input.type = 'hidden';
      input.name = campo[0];
      input.value = campo[1];
      form.append(input);
    });
    document.body.append(form);
    form.submit();
  }

  var limiteAllegatoLex = 12 * 1024 * 1024;

  function pacchettoGrandeLex(file) {
    return file.size > limiteAllegatoLex && /\.(?:zip|json|mdb)$/i.test(file.name);
  }

  async function caricaPacchettoLexABlocchi(file, onProgress) {
    var base = '/api/v1/ui/import/quickorganizer/upload-session';
    var token = document.querySelector('meta[name="csrf-token"]');
    async function invia(url, body, json) {
      var headers = { Accept: 'application/json' };
      if (token && token.content) headers['X-CSRF-Token'] = token.content;
      if (json) headers['Content-Type'] = 'application/json';
      var response = await fetch(url, {
        method: 'POST', credentials: 'same-origin', headers: headers, body: json ? JSON.stringify(body) : body,
      });
      var result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.errore || 'Caricamento del pacchetto interrotto.');
      return result;
    }
    var sessione = await invia(base, { filename: file.name, totalSize: file.size }, true);
    var dimensione = sessione.chunkSizeBytes;
    var totale = sessione.totalChunks;
    if (!/^[a-f0-9]{32}$/.test(sessione.uploadId || '') || !Number.isSafeInteger(dimensione) || dimensione < 1 ||
        totale !== Math.ceil(file.size / dimensione)) throw new Error('Sessione di caricamento non valida.');
    var sessionUrl = base + '/' + sessione.uploadId;
    for (var index = 0; index < totale; index += 1) {
      var body = new FormData();
      body.append('chunk', file.slice(index * dimensione, (index + 1) * dimensione), file.name);
      body.append('index', String(index));
      body.append('totalChunks', String(totale));
      await invia(sessionUrl + '/chunk', body, false);
      onProgress('Caricati ' + (index + 1) + ' blocchi su ' + totale + '.');
    }
    onProgress('IUSENTRA sta ricomponendo e verificando il pacchetto.');
    var esito = await invia(sessionUrl + '/completa', { totalChunks: totale }, true);
    if (!/^[a-f0-9]{32}$/.test(esito.importId || '')) throw new Error('Anteprima del pacchetto non disponibile.');
    return esito.importId;
  }

  async function handleUpload(event) {
    var sessionId = state.sessionId;
    var docs = documentsHelper();
    var bridge = browserBridge();
    var selected = Array.prototype.slice.call((event && event.target && event.target.files) || []);
    var slots = Math.max(0, 4 - state.attachments.length);
    var boundedFiles = selected.slice(0, slots);
    var files = boundedFiles.filter(function (file) { return file.size > 0 && (file.size <= limiteAllegatoLex || pacchettoGrandeLex(file)); });
    if (uploadInput) uploadInput.value = '';
    if (!files.length) {
      if (selected.length) {
        setStatus(slots ? 'Scegli documenti fino a 12 MB oppure un pacchetto ZIP, JSON o MDB.' : 'Puoi tenere al massimo 4 documenti nella chat.');
      }
      return;
    }

    setStatus('Lex sta leggendo i documenti caricati...');
    var parsed = [];
    var documenti = files.filter(function (file) { return !pacchettoGrandeLex(file); });
    if (documenti.length && docs && bridge && bridgeConfig) {
      try {
        var result = await docs.parseAttachments({
          files: documenti,
          remoteHosted: Boolean(bridgeConfig.remoteHosted),
          bridge: bridge,
          config: bridgeConfig,
        });
        parsed = Array.isArray(result && result.attachments) ? result.attachments : [];
      } catch {
        // Il caricamento nel fascicolo rimane disponibile durante un errore del lettore.
      }
    }

    var originals = await Promise.all(files.map(async function (file) {
      if (pacchettoGrandeLex(file)) {
        if (!window.crypto) return null;
        var idPacchetto = Array.from(window.crypto.getRandomValues(new Uint8Array(16)), function (byte) {
          return byte.toString(16).padStart(2, '0');
        }).join('');
        return { item: { id: idPacchetto, name: file.name, size_bytes: file.size, archive_only: true }, file: file };
      }
      var index = documenti.indexOf(file);
      var sameFiles = files.filter(function (candidate) {
        return candidate.name === file.name && candidate.size === file.size;
      });
      var item = parsed.find(function (candidate) {
        return candidate && candidate.id && candidate.name === file.name && candidate.size_bytes === file.size &&
          (Number.isInteger(candidate.upload_index) ? candidate.upload_index === index : sameFiles.length === 1);
      });
      if (!window.crypto || !window.crypto.subtle) return item ? { item: item } : null;
      try {
        var digest = await window.crypto.subtle.digest('SHA-256', await file.arrayBuffer());
        var hex = Array.from(new Uint8Array(digest), function (byte) {
          return byte.toString(16).padStart(2, '0');
        }).join('');
        if (!item) {
          var id = Array.from(window.crypto.getRandomValues(new Uint8Array(16)), function (byte) {
            return byte.toString(16).padStart(2, '0');
          }).join('');
          item = { id: id, name: file.name, size_bytes: file.size, mime_type: file.type, archive_only: true };
        }
        return { item: item, file: file, sha256: hex };
      } catch {
        return item ? { item: item } : null;
      }
    }));

    if (sessionId !== state.sessionId) return;
    var disponibili = originals.filter(Boolean).slice(0, Math.max(0, 4 - state.attachments.length));
    disponibili.forEach(function (record) {
      state.attachments.push(record.item);
      if (record.file) attachmentOriginals.set(String(record.item.id), record);
    });
    renderAttachments();
    saveConversationMemory();
    var soloArchivio = disponibili.filter(function (record) { return record.item.archive_only; }).length;
    var saltati = selected.length - disponibili.length;
    var esito = disponibili.length ? 'File aggiunti alla chat: ' + disponibili.length + '.' : 'Nessun file aggiunto.';
    if (soloArchivio) esito += ' Disponibili per l’archiviazione senza testo estratto: ' + soloArchivio + '.';
    if (saltati) esito += ' File esclusi: ' + saltati + '.';
    setStatus(esito);
  }

  function autoResize() {
    if (!input) {
      return;
    }
    input.style.height = 'auto';
    input.style.height = input.value ? Math.min(input.scrollHeight, 132) + 'px' : '44px';
  }

  function setOpen(nextOpen, options) {
    options = options || {};
    state.open = Boolean(nextOpen);
    if (!panel || !fab || !widget) {
      return;
    }

    if (!state.open && state.fullscreen && options.exitFullscreen !== false) {
      setFullscreen(false, { silent: true });
    }

    panel.hidden = !state.open;
    fab.classList.toggle('pct-ai-fab--active', state.open);
    fab.setAttribute('aria-expanded', state.open ? 'true' : 'false');
    widget.classList.toggle('pct-ai-widget--open', state.open);
    restorePosition();

    if (state.open && !isDesktop() && options.mobileFullscreen !== false) {
      setFullscreen(true, { persist: false, silent: true });
    }

    if (state.open) {
      ensureAssistantReady();
      window.requestAnimationFrame(function () {
        if (input && isDesktop()) {
          input.focus();
          autoResize();
        } else if (input) {
          autoResize();
        }
        scrollBottom();
      });
    }
  }

  function toggle(event) {
    if (state.suppressFabClick) {
      state.suppressFabClick = false;
      if (event) {
        event.preventDefault();
        event.stopPropagation();
      }
      return;
    }
    setOpen(!state.open);
  }

  function closeAssistant() {
    if (state.fullscreen) {
      setFullscreen(false, { silent: true });
    }
    setOpen(false, { exitFullscreen: false });
  }

  function finalizeRequest(message, scrollState) {
    state.streaming = false;
    state.pendingFocus = null;
    if (sendButton) {
      sendButton.disabled = false;
    }
    if (!(statusBar && statusBar.classList.contains('is-reflection'))) {
      setStatus(message || 'Assistente pronto.');
    }
    if (messages && scrollState && !scrollState.followLatest) {
      messages.scrollTop = scrollState.top;
    } else {
      scrollBottom();
    }
  }

  function captureConversationScroll() {
    return messages ? {
      top: messages.scrollTop,
      followLatest: messages.scrollHeight - messages.scrollTop - messages.clientHeight < 48,
    } : null;
  }

  function payloadBase() {
    trimHistory();
    if (!state.sessionId) {
      state.sessionId = generateSessionId();
    }
    var chatMessages = state.history.slice(-HISTORY_LIMIT).map(function (entry) {
      return {
        role: entry.role,
        content: entry.content,
      };
    });
    var pageContext = currentPageContextPayload();
    return {
      session_id: state.sessionId,
      messages: chatMessages,
      fascicolo_id: state.fascId || '',
      context_label: pageContext.context_label,
      page_context: pageContext.page_context,
      page_path: pageContext.page_path,
      active_context: currentActiveContextPayload(),
    };
  }

  function chatModeFromPageContext(pageContext) {
    var context = String(pageContext || '').toLowerCase();
    if (
      context.indexOf('fascicol') !== -1 ||
      context.indexOf('document') !== -1 ||
      context.indexOf('editor') !== -1
    ) {
      return 'fascicolo';
    }
    if (
      context.indexOf('udienza') !== -1 ||
      context.indexOf('agenda') !== -1 ||
      context.indexOf('scaden') !== -1 ||
      context.indexOf('termine') !== -1
    ) {
      return 'udienza';
    }
    if (
      context.indexOf('telematico') !== -1 ||
      context.indexOf('polisweb') !== -1 ||
      context.indexOf('pdp') !== -1 ||
      context.indexOf('pat') !== -1 ||
      context.indexOf('pct') !== -1
    ) {
      return 'telematico';
    }
    return 'general';
  }

  function buildChatRequestPayload(text) {
    var payload = payloadBase();
    var messagesPayload = payload.messages.slice(-HISTORY_LIMIT);
    var currentText = String(text || '').trim();
    var lastMessage = messagesPayload.length ? messagesPayload[messagesPayload.length - 1] : null;
    if (currentText && !(lastMessage && lastMessage.role === 'user' && String(lastMessage.content || '') === currentText)) {
      messagesPayload.push({ role: 'user', content: currentText });
      messagesPayload = messagesPayload.slice(-HISTORY_LIMIT);
    }
    var explicitMode = String(state.pageContext && state.pageContext.mode || '').trim();
    var mode = explicitMode || chatModeFromPageContext(payload.page_context);
    var fontiDocumento = state.attachments.filter(function (item) { return !item.archive_only; });
    var allegatiArchivio = state.attachments.flatMap(function (item) {
      var original = attachmentOriginals.get(String(item.id || ''));
      return original ? [{ id: item.id, name: item.name, size_bytes: item.size_bytes, archive_sha256: original.sha256 }] : [];
    });
    var requestPayload = {
      session_id: payload.session_id,
      messages: messagesPayload,
      fascicolo_id: payload.fascicolo_id,
      context_label: payload.context_label,
      page_context: payload.page_context,
      page_path: payload.page_path,
      active_context: payload.active_context,
      attachments: fontiDocumento,
      archive_attachments: allegatiArchivio,
      mode: mode,
      page_section: payload.page_context || mode,
    };
    var turnoPrecedente = state.history[state.history.length - 2];
    var rispostaPrecedente = turnoPrecedente && turnoPrecedente.role === 'assistant'
      && turnoPrecedente.meta && turnoPrecedente.meta.answerState;
    if (rispostaPrecedente && rispostaPrecedente.riferimento_sentenza) {
      requestPayload.riferimento_sentenza = rispostaPrecedente.riferimento_sentenza;
    }
    // Il pulsante trasporta il cursore opaco; il backend verifica domanda,
    // filtri, studio e permessi, senza duplicare qui i nomi dei domini.
    if (state.queryContinuation) {
      requestPayload.query_continuation = state.queryContinuation;
    }
    state.queryContinuation = null;
    if (fontiDocumento.length) {
      var docs = documentsHelper();
      requestPayload.attachment_question = currentText;
      requestPayload.attachment_request_mode = 'document_question';
      if (docs && docs.buildPromptBlock) {
        requestPayload.attachment_prompt_block = docs.buildPromptBlock(fontiDocumento);
      }
    }
    if (state.freeWebEnabled && !requestPayload.query_continuation) {
      requestPayload.free_web_enabled = true;
      requestPayload.force_free_web_search = true;
      requestPayload.web_execution_requested = true;
      requestPayload.public_web_forced = true;
      requestPayload.source_mode = 'free_web';
      requestPayload.allow_web_search = true;
    }
    return requestPayload;
  }

  function ensureAssistantReady(forceStatusRefresh) {
    if (forceStatusRefresh) {
      state.runtimeStatusChecked = false;
      state.runtimeStatusPromise = null;
    }
    if (!state.contextPrimed) {
      state.contextPrimed = true;
      primeAssistantContext();
    }
    return ensureStatusCheck(forceStatusRefresh);
  }

  function lexServiceUnavailableMessage() {
    return 'Lex non ha completato la richiesta. Riprova tra poco; se il problema resta, controlla la salute del sistema.';
  }

  function looksLikeHtmlDocument(text) {
    return /<\s*!doctype|<\s*html|<\s*body|<\s*script/i.test(String(text || ''));
  }

  function compactErrorText(text) {
    var cleaned = String(text || '').replace(/\s+/g, ' ').trim();
    if (!cleaned || looksLikeHtmlDocument(cleaned)) {
      return lexServiceUnavailableMessage();
    }
    if (/^(failed to fetch|load failed|networkerror\b)/i.test(cleaned)) {
      return 'Connessione al servizio non riuscita. Riprova la richiesta.';
    }
    if (cleaned.length > 260) {
      return cleaned.slice(0, 257).trim() + '...';
    }
    return cleaned;
  }

  function responseErrorMessage(response, body) {
    var fallback = lexServiceUnavailableMessage();
    var parsed = null;
    try {
      parsed = JSON.parse(body || '{}');
    } catch (_error) {
      parsed = null;
    }
    if (parsed && (parsed.message || parsed.errore || parsed.error)) {
      return compactErrorText(parsed.message || parsed.errore || parsed.error);
    }
    return compactErrorText(body || fallback || ('HTTP ' + response.status));
  }

  function primeAssistantContext() {
    var warmupUrl = widget && widget.dataset ? widget.dataset.warmupUrl || '' : '';
    var warmQuestion = '';
    if (!warmupUrl || state.contextWarmStarted) {
      return;
    }

    state.contextWarmStarted = true;
    if (!state.sessionId) {
      state.sessionId = generateSessionId();
    }

    for (var idx = state.history.length - 1; idx >= 0; idx -= 1) {
      if (state.history[idx] && state.history[idx].role === 'user' && state.history[idx].content) {
        warmQuestion = String(state.history[idx].content);
        break;
      }
    }

    fetch(warmupUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: state.sessionId,
        question: warmQuestion,
        context_label: conversationContextLabel(),
        page_context: currentPageContextPayload().page_context,
        page_path: currentPageContextPayload().page_path,
      }),
      }).catch(function () {
      state.contextWarmStarted = false;
    });
  }

  function ensureStatusCheck(forceRefresh) {
    if (forceRefresh) {
      state.runtimeStatusChecked = false;
      state.runtimeStatusPromise = null;
    }
    if (state.runtimeStatusChecked && !state.runtimeStatusPromise) {
      return Promise.resolve();
    }
    if (state.runtimeStatusPromise) {
      return state.runtimeStatusPromise;
    }
    state.runtimeStatusPromise = Promise.resolve(checkStatus()).finally(function () {
      state.runtimeStatusChecked = true;
      state.runtimeStatusPromise = null;
    });
    return state.runtimeStatusPromise;
  }

  async function sendLocal(text) {
    var publicProtocol = Boolean(state.freeWebEnabled);
    var payload = buildChatRequestPayload(text);
    var referenceLabel = state.pendingFocus && state.pendingFocus.focusLabel ? String(state.pendingFocus.focusLabel) : '';
    var finished = false;

    function finish(finalPayload, ok, transient) {
      if (finished) {
        return;
      }
      finished = true;
      if (ok === false) finalPayload.disableExports = true;
      var scrollState = captureConversationScroll();
      setAnswerPayload(state.currentBubble, finalPayload);
      if (!transient) {
        var historyMeta = { topic: state.pendingFocus && state.pendingFocus.topic || '',
          referenceLabel: Object.prototype.hasOwnProperty.call(finalPayload, 'referenceLabel') ? finalPayload.referenceLabel : referenceLabel };
        if (ok === false) historyMeta.requestFailed = true;
        var publicMemory = publicAnswerMemory(finalPayload);
        if (publicMemory) historyMeta.publicAnswer = publicMemory;
        else historyMeta.answerState = answerStateMemory(finalPayload);
        state.history.push({ role: 'assistant', content: finalPayload.answer, meta: historyMeta });
        saveConversationMemory();
      }
      speakAnswer(finalPayload.answer);
      finalizeThinkingFeedback(ok !== false);
      finalizeRequest(ok === false
        ? 'Richiesta non completata: consulta l’esito della richiesta.'
        : undefined, scrollState);
    }

    var aBlocchi = /^conferma caricamento a blocchi del pacchetto pratiche ([a-f0-9]{32})$/i.exec(text);
    var pacchettoLocale = aBlocchi && attachmentOriginals.get(aBlocchi[1].toLowerCase());
    if (pacchettoLocale && pacchettoGrandeLex(pacchettoLocale.file)) {
      try {
        var importId = await caricaPacchettoLexABlocchi(pacchettoLocale.file, setStatus);
        attachmentOriginals.delete(aBlocchi[1].toLowerCase());
        finish({ answer: 'Pacchetto conservato. Apri l’anteprima prima di importare.',
          lex_unified_chat: { engine: 'Importa pratiche', renderer_blocks: [{ type: 'actions',
            title: 'Pacchetto controllato', items: [{ label: 'Apri anteprima e stato',
              prompt: 'Mostra l’anteprima del pacchetto pratiche ID ' + importId }] }] } }, true);
      } catch (error) {
        finish({ answer: error.message || 'Il caricamento del pacchetto non è riuscito.' }, false, true);
      }
      return;
    }

    var archivio = /^conferma (?:archiviazione allegato|caricamento immagine sito|caricamento pacchetto pratiche) [a-f0-9]{24} ([a-f0-9]{32})$/i.exec(text);
    var letturaIcs = /^mostra gli eventi del file ICS ID ([a-f0-9]{32})(?: pagina [1-9]\d{0,3})?[.!?]?$/i.exec(text);
    var importaIcs = /^importa gli eventi [1-9]\d{0,3}(?: *, *[1-9]\d{0,3}){0,49} del file ICS ID ([a-f0-9]{32})[.!?]?$/i.exec(text);
    var fileRichiesto = archivio || letturaIcs || importaIcs;
    var originale = fileRichiesto && attachmentOriginals.get(fileRichiesto[1].toLowerCase());
    if (originale && documentsHelper()) {
      try {
        var filePayload = await documentsHelper().fileToPayload(originale.file);
        payload.archive_file = filePayload.content_base64.split(',', 2)[1] || '';
      } catch {
        finish({ answer: 'Il file originale non è leggibile. Allegalo di nuovo.' }, false, true);
        return;
      }
    }

    if (!publicProtocol && !payload.attachments?.length && typeof window.iusentraLexRiconciliazione === 'function') {
      var rispostaBancaria = window.iusentraLexRiconciliazione(text);
      if (rispostaBancaria) {
        rispostaBancaria.disableExports = true;
        rispostaBancaria.referenceLabel = '';
        finish(rispostaBancaria, true, true);
        return;
      }
    }

    var mutazioneAnagrafica = /^(?:(?:crea|registra|aggiungi) (?:un )?(?:nuovo )?(?:cliente|soggetto)(?:\s|$)|(?:elimina|cancella) (?:la scheda del |il )?(?:soggetto|cliente)\s|(?:elimina|cancella) (?:i )?(?:soggetti|clienti)\s|(?:modifica|aggiorna) (?:la scheda del |l['’]anagrafica del )(?:soggetto|cliente)(?:\s|$)|conferma (?:creazione (?:soggetto|cliente)|eliminazione soggetto|modifica (?:scheda soggetto|anagrafica cliente)|eliminazione multipla soggetti|eliminazione anagrafica client[ei]) )/i.test(text);
    var elencoSoggetti = /^(?:elenca(?:mi)?|mostra(?:mi)?|cerca(?:mi)?) (?:i )?soggetti(?:\s|[.!?]?$)/i.test(text);
    var procedimentiCliente = /^(?:(?:aggiungi|registra|annota) (?:un |il )?procedimento (?:per il|del|al) cliente|(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?procedimenti del cliente|conferma aggiunta procedimento cliente)\b/i.test(text);
    var noteFaldone = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?note del faldone del cliente|(?:aggiorna|imposta|sostituisci) (?:la )?nota (?:della sezione .+? )?del faldone del cliente|conferma aggiornamento nota faldone)\b/i.test(text);
    var zipCartellaCliente = /^(?:scarica|esporta|genera) (?:lo |il |la )?(?:zip (?:della |del )?(?:cartella|faldone)|(?:cartella|faldone) in zip) del cliente\b/i.test(text);
    var invitiPortale = /^(?:(?:mostra(?:mi)?|elenca(?:mi)?|leggi(?:mi)?) (?:gli )?inviti (?:del|al) portale del cliente|(?:crea|predisponi|genera) (?:un |l['’])?invito al portale (?:del|per il) cliente|revoca (?:l['’])?invito (?:del|al) portale|conferma (?:creazione|revoca) invito portale)\b/i.test(text);
    var documentiPortale = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?richieste di documenti (?:del|nel) portale del fascicolo|(?:richiedi|chiedi) (?:il documento )?[«“"].+?[»”"] (?:nel|dal) portale del fascicolo|conferma richiesta documento portale)\b/i.test(text);
    var archivioPortale = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?documenti (?:(?:del|nel) portale clienti|ricevuti (?:del|nel) portale(?: clienti)?) del fascicolo|(?:mostra(?:mi)?|apri|scarica|leggi(?:mi)?|sintetizza) (?:il )?documento .+? (?:del|nel) portale(?: clienti)? del fascicolo)\b/i.test(text);
    var revisionePortale = /^(?:(?:approva|respingi|rifiuta) (?:il )?documento .+? (?:nel|del) portale clienti del fascicolo|conferma revisione documento portale)\b/i.test(text);
    var conversazionePortale = /^(?:(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?) (?:la conversazione|i messaggi)|(?:esporta|scarica) (?:la conversazione|lo storico dei messaggi)) (?:del|nel) portale clienti del fascicolo\b/i.test(text);
    var invioPortale = /^(?:(?:invia|pubblica) (?:un |il )?messaggio [«“"][\s\S]+[»”"] (?:nel|sul) portale clienti del fascicolo|conferma invio messaggio portale)\b/i.test(text);
    var appuntamentiPortale = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:gli )?appuntamenti (?:del|nel) portale clienti del fascicolo|(?:proponi|crea|fissa) (?:un |l['’])?appuntamento [«“"].+?[»”"] (?:nel|sul) portale clienti del fascicolo|conferma appuntamento portale cliente)\b/i.test(text);
    var impostazioniPortale = /^(?:(?:mostra(?:mi)?|leggi(?:mi)?|elenca(?:mi)?|modifica|aggiorna|imposta) (?:le )?impostazioni del portale clienti|conferma impostazioni portale clienti)\b/i.test(text);
    var riepilogoPortale = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:i )?(?:riepiloghi finali|pacchetti finali) (?:del|nel) portale clienti del fascicolo|(?:prepara|crea|genera) (?:il )?(?:riepilogo finale|pacchetto finale) (?:del|nel) portale clienti del fascicolo|conferma riepilogo finale portale cliente)\b/i.test(text);
    var firmePortale = /^(?:(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:le )?richieste (?:di )?firma (?:del|nel) portale clienti del fascicolo|richiedi (?:la )?firma (?:del|per il) (?:documento|pdf archiviato) id|conferma richiesta firma portale cliente)\b/i.test(text);
    var privacyPortale = /^(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:(?:i )?consensi (?:privacy )?(?:del|nel)|(?:l['’])?informativa (?:privacy )?(?:corrente (?:del|nel)|registrata del consenso id [a-z0-9_-]+ nel)) portale clienti del fascicolo\b/i.test(text);
    var questionariPortale = /^(?:elenca(?:mi)?|mostra(?:mi)?|leggi(?:mi)?) (?:(?:i |le )?(?:questionari|sondaggi|valutazioni)|(?:il )?questionario id [a-z0-9_-]+) (?:del|nel) portale clienti del fascicolo\b/i.test(text);
    var mutazioneScadenza = /^(?:(?:completa|chiudi|(?:segna|marca) come (?:completata|adempiuta)) (?:la )?scadenza|(?:sposta|aggiorna|cambia) (?:la )?(?:data (?:della )?)?scadenza|(?:elimina|cancella|modifica) (?:la )?scadenza|(?:crea|aggiungi|registra) (?:una )?scadenza|conferma (?:completamento|nuova data|creazione|eliminazione|modifica) scadenza)\b/i.test(text);
    var calcoloScadenza = /^(?:calcola (?:un |il )?termine(?: (?:dello scadenziario|processuale))? dal |(?:elenca|mostra) (?:i )?(?:preset|profili) (?:dei termini|dello scadenziario)\b)/i.test(text);
    var dettaglioScadenza = /^(?:mostra(?:mi)?|leggi|apri) (?:(?:il dettaglio|i dettagli) della |la fonte della |la )?scadenza\s+/i.test(text);
    var esportaScadenze = /^(?:esporta|scarica) (?:tutte )?(?:le )?scadenze\b.*\b(?:csv|pdf|ics|ical)[.!?]?$/i.test(text);
    var completaScadenze = /^(?:(?:completa|chiudi) (?:le )?scadenze|conferma completamento scadenze)\b/i.test(text);
    var esitoUdienza = /^(?:(?:registra|mostra(?:mi)?|leggi) (?:l['’])?esito (?:dell['’])?udienza|conferma esito udienza)\b/i.test(text);
    var avviaUdienza = /^(?:(?:avvia (?:la )?preparazione (?:dell['’])?udienza|prepara (?:l['’])?udienza) (?:id |del )|conferma preparazione udienza\b)/i.test(text);
    var passiUdienza = /^(?:(?:mostra|leggi|aggiorna|modifica|archivia|elimina) (?:la )?preparazione (?:dell['’])?udienza id |(?:elenca|mostra) (?:le )?preparazioni (?:d['’])?udienza\b|conferma aggiornamento preparazione udienza\b)/i.test(text);
    var verbaleUdienza = /^(?:(?:crea|mostra|apri) (?:il )?(?:documento del )?verbale (?:della )?preparazione (?:dell['’])?udienza id |conferma documento verbale udienza\b)/i.test(text);
    var dettaglioAppuntamento = /^(?:mostra(?:mi)?|leggi|apri) (?:(?:il dettaglio|i dettagli) (?:dell['’]|del )|l['’]|il )?(?:appuntamento|udienza)\s+/i.test(text);
    var mutazioneAppuntamento = /^(?:(?:sposta|rinvia|riprogramma|conferma|annulla|completa|riapri|modifica|aggiorna|elimina|cancella|segna come rinviato) (?:il |l['’])?appuntamento|conferma (?:spostamento|stato|modifica|eliminazione) appuntamento)\b/i.test(text);
    var creaAppuntamento = /^(?:(?:crea|fissa|prenota|registra) (?:un |una |un['’])?(?:appuntamento|udienza|promemoria)|conferma creazione appuntamento)\b/i.test(text);
    var registraOreLavorate = /^(?:registra|aggiungi)\s+\d{1,6}\s+(?:minuti|ore)\s+(?:di lavoro\s+)?per\s+["«“]/i.test(text);
    var statoVoceTimesheet = /^(?:(?:valida|annulla|riapri) (?:la )?voce (?:del )?timesheet|conferma stato voce timesheet)\b/i.test(text);
    var propostaTimesheet = /^(?:(?:esamina|conferma|scarta|esegui decisione) (?:la )?proposta (?:del )?timesheet)\b/i.test(text);
    var timerTimesheet = /^(?:(?:avvia|modifica|mostra|leggi|pausa|sospendi|riprendi|ferma|scarta) (?:il )?timer|conferma scarto timer)\b/i.test(text);
    var prioritaStudio = /^(?:(?:mostra(?:mi)?|apri|leggi|segna (?:come )?letta) (?:la )?priorit[àa] id |(?:mostra(?:mi)?|elenca(?:mi)?|quali sono) (?:le )?priorit[àa] dello studio)/i.test(text);
    var ricercaStudio = /^(?:cerca(?:mi)?|trova(?:mi)?|ricerca) (?:(?:nel|nello) studio|negli archivi dello studio)\s/i.test(text);
    var aggiornaRicerca = /^(?:(?:aggiorna|ricostruisci) (?:l['’]indice )?.*ricerca|conferma aggiornamento indice ricerca)\b/i.test(text);
    var azioneOggi = /^(?:(?:accetta|avvia|completa|rifiuta|rinvia|delega) (?:l['’])?attività (?:di oggi|del piano del giorno)|conferma stato attività oggi)\b/i.test(text);
    var propostaOggi = /^proponi (?:un[ao]? )?(?:compito|scadenza|appuntamento|bozza PEC) (?:per|da) (?:l['’])?attività (?:di oggi|del piano del giorno)\b/i.test(text);
    var dettaglioOggi = /^(?:mostra(?:mi)?|leggi|apri) (?:il dettaglio dell['’]attività|(?:le )?fonti dell['’]attività) (?:di oggi|del piano del giorno)\b/i.test(text);
    var aggiornamentoOggi = /^(?:(?:aggiorna|ricostruisci) (?:il )?piano (?:del giorno|di oggi)|(?:mostra(?:mi)?|controlla|leggi) (?:lo )?stato dell['’]aggiornamento (?:di oggi|del piano del giorno))\b/i.test(text);
    var coperturaOggi = /^(?:mostra(?:mi)?|controlla|leggi) (?:la )?(?:copertura|stato) delle fonti (?:di oggi|del piano del giorno)\b/i.test(text);
    var anteprimaOggi = /^(?:mostra(?:mi)?|calcola|consulta) (?:l['’])?anteprima del piano\b/i.test(text);
    var arretratoOggi = /^(?:mostra(?:mi)?|elenca(?:mi)?|leggi|consulta) (?:le )?(?:attività arretrate|l['’]arretrato|arretrato) (?:di oggi|del piano del giorno)\b/i.test(text);
    var codaPanoramica = /^(?:mostra(?:mi)?|elenca|leggi|consulta) (?:cosa lavorare adesso in panoramica|la coda della panoramica|la voce della panoramica id)\b/i.test(text);
    var schedaPanoramica = /^(?:mostra(?:mi)?|elenca|leggi|consulta) (?:la scheda )?(?:azioni urgenti di oggi|operazioni di oggi|agenda|pec|email ordinarie|messaggi dei clienti|pres[iì]di di notifica|incassi da seguire|parcelle da incassare|conferimenti mancanti|fascicoli prioritari) (?:della|in) panoramica\b/i.test(text);
    var distribuzionePanoramica = /^(?:mostra(?:mi)?|leggi|consulta) (?:la )?(?:scheda )?(?:distribuzione delle scadenze|scadenze per priorità) (?:della|in) panoramica\b/i.test(text);
    var economicoPanoramica = /^(?:mostra(?:mi)?|leggi|consulta) (?:il )?(?:riepilogo|quadro) economico (?:della|in) panoramica\b/i.test(text);
    var registraIncasso = /^(?:registra (?:un |l['’])?incasso |conferma (?:registrazione|storno) incasso |storna (?:il )?movimento id |(?:elenca|mostra(?:mi)?|leggi) (?:gli )?incassi della parcella id )/i.test(text);
    var anagrafichePanoramica = /^(?:mostra(?:mi)?|leggi|consulta) (?:le |la scheda )?anagrafiche (?:ancora )?da completare (?:della|in) panoramica\b/i.test(text);
    var suggerimentiPanoramica = /^(?:mostra(?:mi)?|leggi|consulta) (?:i )?suggerimenti(?: (?:di )?lex)? (?:della|in) panoramica\b/i.test(text);
    var salvaConferimento = /^(?:salva (?:il )?conferimento dal preventivo id |conferma salvataggio conferimento |(?:registra|annota)(?: in chat)? la firma gi[àa] apposta (?:sul|del) conferimento id |conferma firma già apposta |(?:registra|annota)(?: in chat)? l['’]accettazione(?: in studio)? del preventivo id |conferma accettazione in studio )/i.test(text);
    var registroAudit = /^(?:(?:mostra(?:mi)?|elenca(?:mi)?|leggi|esporta) (?:il )?registro (?:delle )?attivit[àa] degli utenti|(?:mostra(?:mi)?|leggi|apri) (?:il )?evento (?:audit|del registro attività) id )/i.test(text);
    var registroTrattamenti = /^(?:(?:crea|registra) (?:un )?(?:nuovo )?trattamento privacy|conferma (?:nuovo|eliminazione|modifica) trattamento|(?:elimina|modifica) (?:il )?trattamento (?:privacy )?id)\b|^(?:mostra(?:mi)?|leggi|consulta|elenca|apri) (?:il )?(?:(?:riepilogo del )?registro (?:dei )?trattamenti|trattamento (?:privacy )?id)\b/i.test(text);
    var modificaPermessi = /^(?:(?:concedi|nega|ripristina) (?:il )?permesso |conferma modifica permesso )/i.test(text);
    if (!modificaPermessi && !registroTrattamenti && !registroAudit && !salvaConferimento && !suggerimentiPanoramica && !anagrafichePanoramica && !registraIncasso && !economicoPanoramica && !distribuzionePanoramica && !schedaPanoramica && !codaPanoramica && !arretratoOggi && !anteprimaOggi && !coperturaOggi && !aggiornamentoOggi && !dettaglioOggi && !propostaOggi && !azioneOggi && !aggiornaRicerca && !ricercaStudio && !prioritaStudio && !timerTimesheet && !propostaTimesheet && !statoVoceTimesheet && !registraOreLavorate && !creaAppuntamento && !mutazioneAppuntamento && !dettaglioAppuntamento && !verbaleUdienza && !passiUdienza && !avviaUdienza && !esitoUdienza && !completaScadenze && !esportaScadenze && !dettaglioScadenza && !calcoloScadenza && !mutazioneScadenza && !questionariPortale && !privacyPortale && !firmePortale && !riepilogoPortale && !impostazioniPortale && !appuntamentiPortale && !invioPortale && !conversazionePortale && !revisionePortale && !archivioPortale && !documentiPortale && !invitiPortale && !mutazioneAnagrafica && !elencoSoggetti && !procedimentiCliente && !noteFaldone && !zipCartellaCliente && !publicProtocol && !payload.attachments?.length && typeof window.iusentraLexMenu === 'function') {
      var rispostaMenu = window.iusentraLexMenu(text);
      if (rispostaMenu) {
        finish({ answer: rispostaMenu, disable_exports: true, referenceLabel: '' }, true);
        return;
      }
    }

    return fetch(widget.dataset.chatUrl || '/api/assistente/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (body) {
          throw new Error(responseErrorMessage(response, body));
        });
      }
      if (!response.body) {
        throw new Error('La risposta progressiva non e supportata da questa sessione.');
      }

      var reader = response.body.getReader();
      var decoder = new TextDecoder();
      var buffer = '';
      var full = '';
      function finishStream(receivedDone) {
        if (finished) return;
        if (publicProtocol || !String(full).trim() || !receivedDone) {
          finish(normalizeAssistantPayload({
            answer: (!publicProtocol && String(full).trim() ? full + '\n\n' : '')
              + 'La risposta si è interrotta prima dell’esito finale. Riprova la richiesta.',
            source_mode: publicProtocol ? 'free_web' : undefined,
            public_web_synthesis: publicProtocol ? { status: 'stream_incomplete' } : undefined,
            disable_exports: true,
            warnings: ['Esito finale della richiesta non ricevuto.'],
          }, { question: text }), false);
          return;
        }
        finish(normalizeAssistantPayload(
          { answer: full, citations: [], question: text, referenceLabel: referenceLabel },
          { question: text }
        ), true);
      }

      function readChunk() {
        return reader.read().then(function (result) {
          if (result.done) {
            finishStream(false);
            return;
          }

          buffer += decoder.decode(result.value, { stream: true });
          var lines = buffer.split('\n');
          buffer = lines.pop();

          lines.forEach(function (line) {
            if (finished) return;
            if (line.indexOf('data: ') !== 0) {
              return;
            }

            var raw = line.slice(6).trim();
              if (raw === '[DONE]') {
                finishStream(true);
                return;
              }

            try {
              var data = JSON.parse(raw);
              if (data.source_mode === 'free_web') {
                publicProtocol = true;
              }
              if (data.progress && state.thinking && !finished) {
                state.thinking.serverProgress = String(data.progress);
                renderThinkingStatus();
                return;
              }
              if (data.payload && !finished) {
                var publicPayload = normalizeAssistantPayload(data.payload, { question: text });
                var comparison = data.payload.public_web_synthesis;
                finish(publicPayload, !comparison || comparison.status === 'ok');
                return;
              }
              if (data.errore) {
                finish(normalizeAssistantPayload({
                  answer: 'Attenzione: ' + compactErrorText(data.errore),
                  disable_exports: true,
                  warnings: ['La richiesta non è stata completata.'],
                }, { question: text }), false);
                return;
              }
              if (data.token) {
                var tokenScroll = captureConversationScroll();
                markThinkingTokenReceived();
                full += data.token;
                setBubbleContent(state.currentBubble, full);
                if (tokenScroll && !tokenScroll.followLatest) messages.scrollTop = tokenScroll.top;
                else scrollBottom();
              }
            } catch (error) {
              finish(
                normalizeAssistantPayload(
                  { answer: 'Risposta non leggibile ricevuta dal servizio.', citations: [], question: text, referenceLabel: referenceLabel },
                  { question: text }
                ),
                false
              );
            }
          });

          if (state.streaming) {
            return readChunk();
          }

          return null;
        });
      }

      return readChunk();
    }).catch(function (error) {
      finish(normalizeAssistantPayload({
        answer: compactErrorText(error && error.message || lexServiceUnavailableMessage()),
        disable_exports: true,
        warnings: ['La richiesta non è stata completata.'],
      }, { question: text }), false);
    });
  }

  function sendViaCompanion(text) {
    if (!browserBridge() || !bridgeConfig) {
      setBubbleContent(state.currentBubble, 'AI locale non disponibile in questa sessione.');
      finalizeRequest('AI locale non disponibile.');
      return;
    }

    var preparedFocusLabel = state.pendingFocus && state.pendingFocus.focusLabel ? String(state.pendingFocus.focusLabel) : '';
    var preparedOpeningLine = '';
    var preparedLegalReferenceGuardActive = false;
    var preparedConfidenceLabel = '';
    var preparedConfidenceReason = '';
    var preparedConfidenceValue = 0;
    var preparedSources = [];
    var preparedCitations = [];
    browserBridge()
      .fetchServerContext(bridgeConfig, {
        question: text,
        messages: state.history.slice(-HISTORY_LIMIT).map(function (entry) {
          return {
            role: entry.role,
            content: entry.content,
          };
        }),
        fascicolo_id: state.fascId || '',
        session_id: state.sessionId || generateSessionId(),
        context_label: currentPageContextPayload().context_label,
        page_context: currentPageContextPayload().page_context,
        page_path: currentPageContextPayload().page_path,
        attachments: state.attachments.filter(function (item) { return !item.archive_only; }),
      })
      .then(function (prepared) {
        if (prepared && Object.prototype.hasOwnProperty.call(prepared, 'focus_label')) {
          preparedFocusLabel = String(prepared.focus_label || '').trim();
        }
        preparedOpeningLine = String(prepared && prepared.opening_line || '').trim();
        preparedLegalReferenceGuardActive = Boolean(prepared && prepared.legal_reference_guard_active);
        preparedConfidenceLabel = String(prepared && (prepared.confidence_label || prepared.confidenceLabel || '') || '').trim();
        preparedConfidenceReason = String(prepared && (prepared.confidence_reason || prepared.confidenceReason || '') || '').trim();
        preparedConfidenceValue = Number(prepared && prepared.confidence || 0);
        preparedSources = Array.isArray(prepared && prepared.sources) ? prepared.sources.slice() : [];
        preparedCitations = Array.isArray(prepared && prepared.citations) ? prepared.citations.slice() : [];
        if ((String(prepared && prepared.query_type || '').trim() === 'social_only' || String(prepared && prepared.query_type || '').trim() === 'direct_answer' || String(prepared && prepared.query_type || '').trim() === 'workflow_answer' || String(prepared && prepared.query_type || '').trim() === 'governed_chat_blocked') && prepared && prepared.answer) {
          return {
            answer: String(prepared.answer || '').trim(),
            citations: preparedCitations,
            sources: preparedSources,
            confidence: prepared.confidence || preparedConfidenceValue,
            confidenceLabel: prepared.confidence_label || preparedConfidenceLabel,
            confidenceReason: prepared.confidence_reason || preparedConfidenceReason,
            question: text,
            referenceLabel: '',
            disableExports: Boolean(prepared.disable_exports),
            legalReferenceGuardActive: preparedLegalReferenceGuardActive,
          };
        }
        var partial = '';
        return browserBridge()
          .streamCompanionRagQuery(bridgeConfig, prepared, {
            onToken: function (token) {
              markThinkingTokenReceived();
              partial += String(token || '');
              setBubbleContent(state.currentBubble, partial);
              scrollBottom();
            },
          })
          .catch(function (error) {
            error = error || new Error('Servizio locale non raggiungibile.');
            error.__companionStage = true;
            error.__partialAnswer = partial;
            throw error;
          });
      })
      .then(function (payload) {
        if (!payload.answer && state.currentBubble) {
          payload.answer = state.currentBubble.textContent || '';
        }
        if (!Array.isArray(payload.sources) || !payload.sources.length) {
          payload.sources = Array.isArray(payload.sources) && payload.sources.length ? payload.sources : [];
          if (preparedSources.length) {
            payload.sources = preparedSources.slice();
          }
        }
        if (!Array.isArray(payload.citations) || !payload.citations.length) {
          payload.citations = Array.isArray(payload.citations) && payload.citations.length ? payload.citations : [];
          if (preparedCitations.length) {
            payload.citations = preparedCitations.slice();
          }
        }
        if (!Object.prototype.hasOwnProperty.call(payload, 'confidence') && preparedConfidenceValue) {
          payload.confidence = preparedConfidenceValue;
        }
        if (!payload.confidenceLabel && preparedConfidenceLabel) {
          payload.confidenceLabel = preparedConfidenceLabel;
        }
        if (!payload.confidenceReason && preparedConfidenceReason) {
          payload.confidenceReason = preparedConfidenceReason;
        }
        payload.question = text;
        if (Object.prototype.hasOwnProperty.call(payload, 'referenceLabel')) {
          payload.referenceLabel = String(payload.referenceLabel || '').trim();
        } else {
          payload.referenceLabel = String(preparedFocusLabel || '').trim();
        }
        payload = normalizeAssistantPayload(payload, {
          question: text,
          openingLine: preparedOpeningLine,
          legalReferenceGuardActive: Boolean(payload.legalReferenceGuardActive || preparedLegalReferenceGuardActive)
        });
        var preparedScroll = captureConversationScroll();
        var preparedHistoryMeta = {
          topic: state.pendingFocus && state.pendingFocus.topic || '',
          referenceLabel: payload.referenceLabel,
        };
        var preparedPublicMemory = publicAnswerMemory(payload);
        if (preparedPublicMemory) preparedHistoryMeta.publicAnswer = preparedPublicMemory;
        else preparedHistoryMeta.answerState = answerStateMemory(payload);
        setAnswerPayload(state.currentBubble, payload);
        state.history.push({
          role: 'assistant',
          content: String(payload.answer || '').trim(),
          meta: preparedHistoryMeta,
        });
        saveConversationMemory();
        speakAnswer(payload.answer || '');
        finalizeThinkingFeedback(true);
        finalizeRequest('Risposta generata sul dispositivo locale.', preparedScroll);
      })
      .catch(function (error) {
        if (!error || !error.__companionStage) {
          finalizeThinkingFeedback(false);
          setBubbleHtml(state.currentBubble, renderServerPreparationHelp(error));
          finalizeRequest(
            Number(error && error.httpStatus || 0) === 401 || Number(error && error.httpStatus || 0) === 403
              ? 'Sessione IUSENTRA da rinnovare.'
              : 'Preparazione della richiesta non riuscita.'
          );
          return;
        }
        var outdated = Number(error && error.httpStatus || 0) === 404;
        if (outdated) {
          finalizeThinkingFeedback(false);
          setBubbleHtml(state.currentBubble, renderCompanionHelp(true));
          finalizeRequest('Aggiornamento del servizio locale richiesto.');
          return;
        }
        if (isCompanionTransportError(error)) {
          if (!bridgeConfig.remoteHosted) {
            setStatus('Servizio locale del dispositivo non raggiungibile, attivo il percorso alternativo sul motore locale di IUSENTRA...');
            sendLocal(text);
            return;
          }
          finalizeThinkingFeedback(false);
          setBubbleHtml(state.currentBubble, renderCompanionHelp(false));
          finalizeRequest('Servizio locale non raggiungibile.');
          return;
        }
        if (error && error.__partialAnswer) {
          finalizeThinkingFeedback(false);
          setBubbleHtml(
            state.currentBubble,
            renderMarkdown(error.__partialAnswer) +
              '<div class="small text-warning mt-3">La risposta si e\' interrotta prima del completamento.</div>' +
              '<div class="small mt-2"><code>' + escapeHtml((error && error.message) || 'Errore operativo del modulo AI locale.') + '</code></div>'
          );
          state.history.push({
            role: 'assistant',
            content: String(error.__partialAnswer || '').trim(),
            meta: {
              topic: state.pendingFocus && state.pendingFocus.topic || '',
              referenceLabel: preparedFocusLabel,
            },
          });
          saveConversationMemory();
          finalizeRequest('Risposta interrotta dal servizio locale del dispositivo.');
          return;
        }
        finalizeThinkingFeedback(false);
        setBubbleHtml(state.currentBubble, renderCompanionRuntimeHelp(error));
        finalizeRequest('Servizio locale del dispositivo raggiunto, ma la richiesta non e\' andata a buon fine.');
      });
  }

  function send() {
    if (state.streaming || !input) {
      return;
    }

    var text = String(input.value || '').trim();
    if (!text) {
      return;
    }

    if (typeof window.lexSuggerimentoLocale === 'function') {
      var suggestion = window.lexSuggerimentoLocale(text);
      if (suggestion) {
        input.value = suggestion;
        autoResize();
        setStatus('Verifica la domanda proposta e premi invio per confermare.');
        input.focus();
        return;
      }
    }

    input.value = '';
    autoResize();
    if (voiceHelper()) {
      voiceHelper().cancelSpeech();
    }

    state.pendingFocus = resolveConversationFocus(text, state.history.slice(-HISTORY_LIMIT));
    state.history.push({
      role: 'user',
      content: text,
      meta: {
        topic: state.pendingFocus.topic || '',
        focusLabel: state.pendingFocus.focusLabel || '',
      },
    });
    saveConversationMemory();
    appendMessage('user', text);

    state.currentBubble = appendMessage('assistant', '');
    state.streaming = true;
    startThinkingFeedback(text);
    if (sendButton) {
      sendButton.disabled = true;
    }

    sendLocal(text);
  }

  function updateBadge(ok, label) {
    if (!badge) {
      return;
    }

    // Il nome tecnico del modello resta nel suggerimento, non nel testo (verifica visiva LEX-28).
    badge.textContent = ok ? 'Motore AI attivo' : label;
    badge.title = ok ? 'Modello in uso: ' + label : '';
    badge.classList.toggle('is-offline', !ok);
    badge.classList.toggle('is-online', ok);
  }

  function checkRemoteStatus() {
    if (!browserBridge() || !bridgeConfig) {
      updateBadge(false, 'AI locale assente');
      setStatus('AI locale non disponibile in questa sessione.');
      return;
    }

    browserBridge()
      .fetchRuntimeStatus(bridgeConfig)
      .then(function (data) {
        var runtime = data.runtime || {};
        var ready = Boolean(data.runtime_online || runtime.status === 'ready');
        var modelLabel = (data.resolved_models && data.resolved_models.chat) || 'Servizio locale';
        updateBadge(ready, ready ? modelLabel : 'Servizio locale offline');
        setStatus(
          ready
            ? 'Lex e\' collegato al servizio locale di questo dispositivo.'
            : 'Il servizio locale di questo dispositivo non e\' ancora operativo.'
        );
      })
      .catch(function () {
        browserBridge()
          .fetchCompanionPing(bridgeConfig)
          .then(function () {
            updateBadge(false, 'AI locale non pronta');
            setStatus('Local Signer raggiungibile, ma il motore locale non e\' operativo su questo dispositivo.');
          })
          .catch(function () {
            updateBadge(false, 'Servizio locale offline');
            setStatus('Il servizio locale non risponde su questo dispositivo.');
          });
      });
  }

  function checkStatus() {
    bridgeConfig = browserBridge() && widget ? browserBridge().rootConfig(widget) : null;

    // Lex risponde sempre con il motore delle fonti certe (norme vigenti, regole e calcoli del software):
    // il modello linguistico, se c'è, si aggiunge per la stesura. Senza modello Lex non è «offline».
    fetch(widget.dataset.statusUrl || '/api/assistente/stato')
      .then(function (response) { return response.json(); })
      .then(function (data) {
        if (data.ok) {
          updateBadge(true, data.modello_attivo || 'Operativo');
          setStatus(isPortableClient() ? 'Lex usa il motore AI dello studio su questo dispositivo.' : 'Lex è pronto: fonti certe e modello linguistico attivi.');
        } else {
          updateFonteCertaBadge();
          setStatus('Lex risponde con il motore delle fonti certe: norme vigenti dall\'archivio Normattiva, regole e calcoli del software. Il modello linguistico non è attivo.');
        }
      })
      .catch(function () {
        updateFonteCertaBadge();
        setStatus('Lex risponde con il motore delle fonti certe; lo stato del modello linguistico non è leggibile in questo momento.');
      });
  }

  function updateFonteCertaBadge() {
    if (!badge) {
      return;
    }
    badge.textContent = 'Fonti certe';
    badge.title = 'Risposte dalle norme vigenti e dalle regole del software, senza modello linguistico';
    badge.classList.remove('is-offline');
    badge.classList.add('is-online');
  }

  function getSavedLayout() {
    try {
      var raw = window.localStorage.getItem(storageKey);
      return raw ? JSON.parse(raw) : null;
    } catch (error) {
      return null;
    }
  }

  function saveLayout(layoutPatch) {
    try {
      var current = getSavedLayout() || {};
      var nextLayout = Object.assign({}, current, layoutPatch || {});
      Object.keys(nextLayout).forEach(function (key) {
        if (
          typeof nextLayout[key] === 'undefined' ||
          nextLayout[key] === null ||
          (typeof nextLayout[key] === 'number' && isNaN(nextLayout[key]))
        ) {
          delete nextLayout[key];
        }
      });
      window.localStorage.setItem(storageKey, JSON.stringify(nextLayout));
    } catch (error) {
      return;
    }
  }

  function clearSavedPosition() {
    try {
      window.localStorage.removeItem(storageKey);
    } catch (error) {
      return;
    }
  }

  function clearInlineLayoutStyles() {
    if (!widget) {
      return;
    }
    widget.style.left = '';
    widget.style.top = '';
    widget.style.right = '';
    widget.style.bottom = '';
    widget.style.width = '';
    widget.style.height = '';
    widget.classList.remove('pct-ai-widget--fab-only');
  }

  function applyFullscreenState() {
    if (!widget) {
      return;
    }
    widget.classList.toggle('pct-ai-widget--fullscreen', Boolean(state.fullscreen));
    if (fullscreenButton) {
      fullscreenButton.innerHTML = '<i class="bi bi-' + (state.fullscreen ? 'fullscreen-exit' : 'arrows-fullscreen') + '"></i>';
      fullscreenButton.title = state.fullscreen ? 'Esci da tutto schermo' : 'Apri Lex a tutto schermo';
      fullscreenButton.setAttribute('aria-label', fullscreenButton.title);
      fullscreenButton.classList.toggle('is-active', Boolean(state.fullscreen));
    }
  }

  function setFullscreen(nextFullscreen, options) {
    options = options || {};
    state.fullscreen = Boolean(nextFullscreen);
    if (state.fullscreen) {
      clearInlineLayoutStyles();
      if (widget) {
        widget.classList.remove('pct-ai-widget--custom');
      }
    }
    applyFullscreenState();
    if (options.persist !== false) {
      saveLayout({ fullscreen: state.fullscreen });
    }
    if (!state.fullscreen) {
      restorePosition();
    }
    if (!options.silent) {
      setStatus(state.fullscreen ? 'Lex aperta a tutto schermo.' : 'Lex tornata alla dimensione precedente.');
    }
  }

  function toggleFullscreen() {
    setFullscreen(!state.fullscreen);
  }

  function fabDimensions() {
    if (!fab) {
      return { width: 58, height: 58 };
    }
    var rect = fab.getBoundingClientRect();
    var fallback = window.innerWidth <= 768 ? 65 : 58;
    return {
      width: boundedDimension(rect.width, 44, Math.max(44, window.innerWidth - DRAG_MARGIN * 2), fallback),
      height: boundedDimension(rect.height, 44, Math.max(44, window.innerHeight - DRAG_MARGIN * 2), fallback),
    };
  }

  function safeDesktopBounds(width, height) {
    var maxLeft = Math.max(DRAG_MARGIN, window.innerWidth - width - DRAG_MARGIN);
    var maxTop = Math.max(DRAG_MARGIN, window.innerHeight - height - DRAG_MARGIN);
    var minLeft = DRAG_MARGIN;
    var minTop = DRAG_MARGIN;

    if (isDesktop()) {
      var sidebar = document.querySelector('.iu-sidebar');
      if (sidebar) {
        var sidebarRect = sidebar.getBoundingClientRect();
        var sidebarVisible = sidebarRect.width > 70 && sidebarRect.right > DRAG_MARGIN && sidebarRect.left < DRAG_MARGIN;
        if (sidebarVisible) {
          minLeft = Math.max(minLeft, Math.round(sidebarRect.right) + DRAG_MARGIN);
        }
      }
      var topbar = document.querySelector('.iu-topbar');
      if (topbar) {
        var topbarRect = topbar.getBoundingClientRect();
        var topbarVisible = topbarRect.height > 40 && topbarRect.bottom > DRAG_MARGIN && topbarRect.top <= DRAG_MARGIN;
        if (topbarVisible) {
          minTop = Math.max(minTop, Math.round(topbarRect.bottom) + DRAG_MARGIN);
        }
      }
    }

    return {
      minLeft: Math.min(minLeft, maxLeft),
      minTop: Math.min(minTop, maxTop),
      maxLeft: maxLeft,
      maxTop: maxTop,
    };
  }

  function savedHasFabPosition(layout) {
    return Boolean(layout && finiteNumber(layout.fabLeft) !== null && finiteNumber(layout.fabTop) !== null);
  }

  function currentFabPositionFromWidget() {
    if (!widget) {
      return {};
    }
    var rect = widget.getBoundingClientRect();
    var size = fabDimensions();
    return {
      fabLeft: clamp(rect.right - size.width, DRAG_MARGIN, Math.max(DRAG_MARGIN, window.innerWidth - size.width - DRAG_MARGIN)),
      fabTop: clamp(rect.bottom - size.height, DRAG_MARGIN, Math.max(DRAG_MARGIN, window.innerHeight - size.height - DRAG_MARGIN)),
    };
  }

  function applyFabLayout(layout) {
    if (!widget || !layout || !savedHasFabPosition(layout)) {
      return false;
    }
    var size = fabDimensions();
    var safe = safeDesktopBounds(size.width, size.height);
    var savedLeft = finiteNumber(layout.fabLeft);
    var savedTop = finiteNumber(layout.fabTop);
    if (isDesktop() && (savedLeft < safe.minLeft || savedTop < safe.minTop)) {
      return false;
    }
    var left = clamp(savedLeft || 0, safe.minLeft, safe.maxLeft);
    var top = clamp(savedTop || 0, safe.minTop, safe.maxTop);

    widget.classList.add('pct-ai-widget--custom', 'pct-ai-widget--fab-only');
    widget.style.left = left + 'px';
    widget.style.top = top + 'px';
    widget.style.right = 'auto';
    widget.style.bottom = 'auto';
    widget.style.width = size.width + 'px';
    widget.style.height = size.height + 'px';
    return true;
  }

  function applyCustomLayout(layout) {
    if (!widget || !layout) {
      return;
    }

    var targetWidth = boundedDimension(
      layout.width,
      MIN_WIDGET_WIDTH,
      Math.min(MAX_WIDGET_WIDTH, window.innerWidth - DRAG_MARGIN * 2),
      widget.offsetWidth || 392
    );
    var targetHeight = boundedDimension(
      layout.height,
      MIN_WIDGET_HEIGHT,
      Math.min(MAX_WIDGET_HEIGHT, window.innerHeight - DRAG_MARGIN * 2),
      widget.offsetHeight || 640
    );
    widget.style.width = targetWidth + 'px';
    widget.style.height = targetHeight + 'px';

    var width = targetWidth;
    var height = targetHeight;
    var safe = safeDesktopBounds(width, height);
    var left = finiteNumber(layout.left);
    var top = finiteNumber(layout.top);
    if ((left === null || top === null) && savedHasFabPosition(layout)) {
      var size = fabDimensions();
      left = finiteNumber(layout.fabLeft) + size.width - width;
      top = finiteNumber(layout.fabTop) + size.height - height;
    }
    left = clamp(left === null ? 0 : left, safe.minLeft, safe.maxLeft);
    top = clamp(top === null ? 0 : top, safe.minTop, safe.maxTop);

    widget.classList.add('pct-ai-widget--custom');
    widget.classList.remove('pct-ai-widget--fab-only');
    widget.style.left = left + 'px';
    widget.style.top = top + 'px';
    widget.style.right = 'auto';
    widget.style.bottom = 'auto';
  }

  function resetPosition(options) {
    options = options || {};
    if (!widget) {
      return;
    }

    clearSavedPosition();
    state.fullscreen = false;
    applyFullscreenState();
    widget.classList.remove('pct-ai-widget--custom');
    clearInlineLayoutStyles();
    if (!options.silent) {
      setStatus('Posizione e dimensioni ripristinate in basso a destra.');
    }
  }

  function restorePosition() {
    if (!widget) {
      return;
    }

    var saved = getSavedLayout() || {};
    if (!state.open && saved.fullscreen) {
      saveLayout({ fullscreen: false });
      saved.fullscreen = false;
    }
    state.fullscreen = Boolean(saved.fullscreen && state.open);
    applyFullscreenState();

    if (state.fullscreen) {
      widget.classList.remove('pct-ai-widget--custom');
      clearInlineLayoutStyles();
      return;
    }

    if (!isDesktop()) {
      widget.classList.remove('pct-ai-widget--custom');
      clearInlineLayoutStyles();
      return;
    }

    if (!state.open) {
      if (applyFabLayout(saved)) {
        return;
      }
      widget.classList.remove('pct-ai-widget--custom');
      clearInlineLayoutStyles();
      return;
    }

    if (saved && (saved.width || saved.height || saved.left || saved.top || savedHasFabPosition(saved))) {
      applyCustomLayout(saved);
    } else {
      widget.classList.remove('pct-ai-widget--custom');
      clearInlineLayoutStyles();
    }
  }

  function handlePointerMove(event) {
    if (!state.drag || !widget) {
      return;
    }

    var width = state.drag.width || widget.offsetWidth || 392;
    var height = state.drag.height || widget.offsetHeight || 640;
    var nextLeft = clamp(event.clientX - state.drag.offsetX, DRAG_MARGIN, Math.max(DRAG_MARGIN, window.innerWidth - width - DRAG_MARGIN));
    var nextTop = clamp(event.clientY - state.drag.offsetY, DRAG_MARGIN, Math.max(DRAG_MARGIN, window.innerHeight - height - DRAG_MARGIN));

    widget.classList.add('pct-ai-widget--custom', 'pct-ai-widget--dragging');
    widget.classList.toggle('pct-ai-widget--fab-only', state.drag.kind === 'fab');
    if (state.drag.kind === 'fab') {
      widget.style.width = width + 'px';
      widget.style.height = height + 'px';
    }
    widget.style.left = nextLeft + 'px';
    widget.style.top = nextTop + 'px';
    widget.style.right = 'auto';
    widget.style.bottom = 'auto';
    if (
      Math.abs(event.clientX - state.drag.startX) > DRAG_CLICK_THRESHOLD ||
      Math.abs(event.clientY - state.drag.startY) > DRAG_CLICK_THRESHOLD
    ) {
      state.drag.moved = true;
    }
  }

  function endDrag() {
    if (!state.drag || !widget) {
      return;
    }

    var dragKind = state.drag.kind;
    var moved = state.drag.moved;
    var dragStartedFromFab = state.drag.fromFab;
    widget.classList.remove('pct-ai-widget--dragging');
    if (moved) {
      if (dragKind === 'fab') {
        saveLayout({
          fabLeft: parseFloat(widget.style.left || '0'),
          fabTop: parseFloat(widget.style.top || '0'),
          left: null,
          top: null,
          fullscreen: false,
        });
        state.suppressFabClick = true;
        window.setTimeout(function () {
          state.suppressFabClick = false;
        }, 350);
        setStatus('Icona Lex spostata sul browser corrente.');
      } else {
        saveLayout(Object.assign({
          left: parseFloat(widget.style.left || '0'),
          top: parseFloat(widget.style.top || '0'),
        }, currentFabPositionFromWidget()));
        if (dragStartedFromFab) {
          state.suppressFabClick = true;
          window.setTimeout(function () {
            state.suppressFabClick = false;
          }, 350);
        }
        setStatus('Posizione aggiornata.');
      }
    }
    if (dragKind !== 'fab') {
      widget.classList.remove('pct-ai-widget--fab-only');
    }

    window.removeEventListener('pointermove', handlePointerMove);
    window.removeEventListener('pointerup', endDrag);
    window.removeEventListener('pointercancel', endDrag);
    document.body.classList.remove('pct-ai-no-select');
    state.drag = null;
  }

  function beginWidgetDrag(event, rect, options) {
    options = options || {};
    if (!widget || event.button !== 0 || state.fullscreen) {
      return;
    }

    var width = options.width || rect.width || widget.offsetWidth || 392;
    var height = options.height || rect.height || widget.offsetHeight || 640;
    widget.classList.add('pct-ai-widget--custom');
    widget.classList.toggle('pct-ai-widget--fab-only', options.kind === 'fab');
    widget.style.left = rect.left + 'px';
    widget.style.top = rect.top + 'px';
    widget.style.right = 'auto';
    widget.style.bottom = 'auto';
    if (options.kind === 'fab') {
      widget.style.width = width + 'px';
      widget.style.height = height + 'px';
    }

    state.drag = {
      kind: options.kind || 'panel',
      offsetX: event.clientX - rect.left,
      offsetY: event.clientY - rect.top,
      startX: event.clientX,
      startY: event.clientY,
      width: width,
      height: height,
      fromFab: Boolean(options.fromFab),
      moved: false,
    };

    if (event.currentTarget && event.currentTarget.setPointerCapture && event.pointerId !== undefined) {
      try {
        event.currentTarget.setPointerCapture(event.pointerId);
      } catch (_error) {}
    }
    if (options.preventDefault !== false) {
      event.preventDefault();
    }
    document.body.classList.add('pct-ai-no-select');
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', endDrag);
    window.addEventListener('pointercancel', endDrag);
  }

  function startFabDrag(event) {
    if (!widget || !fab || event.button !== 0 || state.fullscreen) {
      return;
    }

    if (state.open) {
      beginWidgetDrag(event, widget.getBoundingClientRect(), {
        kind: 'panel',
        fromFab: true,
        preventDefault: false,
      });
      return;
    }

    var rect = fab.getBoundingClientRect();
    var size = fabDimensions();
    beginWidgetDrag(event, {
      left: rect.left,
      top: rect.top,
      width: size.width,
      height: size.height,
    }, {
      kind: 'fab',
      width: size.width,
      height: size.height,
      fromFab: true,
      preventDefault: false,
    });
  }

  function startDrag(event) {
    if (!isDesktop() || !widget || event.button !== 0 || state.fullscreen) {
      return;
    }

    var interactiveTarget = event.target.closest('button, textarea, a, input');
    if (interactiveTarget && !interactiveTarget.hasAttribute('data-pct-ai-drag-handle')) {
      return;
    }

    beginWidgetDrag(event, widget.getBoundingClientRect(), { kind: 'panel' });
  }

  function handleResizeMove(event) {
    if (!state.resize || !widget) {
      return;
    }
    var nextWidth = clamp(
      state.resize.startWidth + (event.clientX - state.resize.startX),
      MIN_WIDGET_WIDTH,
      Math.min(MAX_WIDGET_WIDTH, window.innerWidth - DRAG_MARGIN * 2)
    );
    var nextHeight = clamp(
      state.resize.startHeight + (event.clientY - state.resize.startY),
      MIN_WIDGET_HEIGHT,
      Math.min(MAX_WIDGET_HEIGHT, window.innerHeight - DRAG_MARGIN * 2)
    );
    widget.classList.add('pct-ai-widget--custom', 'pct-ai-widget--dragging');
    widget.style.width = nextWidth + 'px';
    widget.style.height = nextHeight + 'px';
    state.resize.moved = true;
  }

  function endResize() {
    if (!state.resize || !widget) {
      return;
    }
    widget.classList.remove('pct-ai-widget--dragging');
    if (state.resize.moved) {
      saveLayout(Object.assign({
        width: parseFloat(widget.style.width || '0'),
        height: parseFloat(widget.style.height || '0'),
        left: parseFloat(widget.style.left || '0') || undefined,
        top: parseFloat(widget.style.top || '0') || undefined,
      }, currentFabPositionFromWidget()));
      setStatus('Dimensioni di Lex aggiornate.');
    }
    window.removeEventListener('pointermove', handleResizeMove);
    window.removeEventListener('pointerup', endResize);
    window.removeEventListener('pointercancel', endResize);
    document.body.classList.remove('pct-ai-no-select');
    state.resize = null;
  }

  function startResize(event) {
    if (!isDesktop() || !widget || event.button !== 0 || state.fullscreen) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    var rect = widget.getBoundingClientRect();
    widget.classList.add('pct-ai-widget--custom');
    widget.style.left = rect.left + 'px';
    widget.style.top = rect.top + 'px';
    widget.style.right = 'auto';
    widget.style.bottom = 'auto';
    state.resize = {
      startX: event.clientX,
      startY: event.clientY,
      startWidth: widget.offsetWidth || MIN_WIDGET_WIDTH,
      startHeight: widget.offsetHeight || MIN_WIDGET_HEIGHT,
      moved: false,
    };
    document.body.classList.add('pct-ai-no-select');
    window.addEventListener('pointermove', handleResizeMove);
    window.addEventListener('pointerup', endResize);
    window.addEventListener('pointercancel', endResize);
  }

  function closestLegacyLexTrigger(target) {
    var node = target;
    while (node && node !== document) {
      if (node.matches && node.matches('[data-lex-open], a[href]')) {
        return node;
      }
      node = node.parentElement;
    }
    return null;
  }

  function agendaCaseContext(detail) {
    detail = Object.assign({}, detail || {});
    if (detail.caseId || window.location.pathname !== '/agenda') {
      return detail;
    }
    var link = document.querySelector(
      '.iu-ag-focus a[href^="/fascicoli/"], .iu-ruolo-scheda__piede a[href^="/fascicoli/"]'
    );
    var match = link && String(link.getAttribute('href') || '').match(/^\/fascicoli\/([^/?#]+)/);
    var caseId = match && match[1] ? match[1] : '';
    if (!caseId) {
      return detail;
    }
    detail.context = 'fascicolo';
    detail.contextType = 'fascicolo';
    detail.caseId = caseId;
    detail.linkedCaseId = detail.linkedCaseId || caseId;
    detail.pagePath = window.location.pathname;
    return detail;
  }

  function contextDetailFromLegacyLink(trigger, href) {
    var detail = Object.assign({}, readExternalLexContext() || {});
    var dataset = trigger.dataset || {};
    var isExplicitTrigger = trigger.hasAttribute('data-lex-open');
    if (dataset.lexContext) {
      detail.context = dataset.lexContext;
    }
    if (dataset.lexLabel) {
      detail.contextLabel = dataset.lexLabel;
    }
    if (dataset.lexTitle) {
      detail.title = dataset.lexTitle;
    }
    if (dataset.lexBody) {
      detail.body = dataset.lexBody;
    }
    if (dataset.lexPagePath) {
      detail.pagePath = dataset.lexPagePath;
    }
    [
      ['lexContextType', 'contextType'],
      ['lexCaseId', 'caseId'],
      ['lexClientId', 'clientId'],
      ['lexPecId', 'pecId'],
      ['lexDocumentId', 'documentId'],
      ['lexLinkedCaseId', 'linkedCaseId'],
      ['lexLinkedClientId', 'linkedClientId'],
      ['lexUserId', 'userId'],
      ['lexPermissionsScope', 'permissionsScope'],
    ].forEach(function (pair) {
      if (dataset[pair[0]]) {
        detail[pair[1]] = dataset[pair[0]];
      }
    });
    if (href && href !== '#lex') {
      try {
        var url = new URL(href, window.location.origin);
        if (url.origin !== window.location.origin || url.pathname !== '/lex') {
          return isExplicitTrigger ? detail : null;
        }
        var context = url.searchParams.get('context');
        if (context) {
          detail.context = context;
        }
        var query = url.searchParams.get('q') || url.searchParams.get('evento') || url.searchParams.get('id');
        if (query && !detail.body) {
          detail.body = 'Contesto selezionato: ' + query;
        }
        detail.pagePath = window.location.pathname || detail.pagePath || '/';
      } catch (_error) {
        detail.pagePath = window.location.pathname || detail.pagePath || '/';
      }
    }
    return agendaCaseContext(detail);
  }

  function openFloatingLexFromLegacyLink(event) {
    var trigger = closestLegacyLexTrigger(event.target);
    if (!trigger) {
      return;
    }
    var href = String(trigger.getAttribute('href') || '').trim();
    var isExplicitTrigger = trigger.hasAttribute('data-lex-open');
    var shouldOpen = isExplicitTrigger || href === '#lex';
    if (!shouldOpen && href) {
      try {
        var url = new URL(href, window.location.origin);
        shouldOpen = url.origin === window.location.origin && url.pathname === '/lex';
      } catch (_error) {
        shouldOpen = href.indexOf('/lex') === 0;
      }
    }
    if (!shouldOpen) {
      return;
    }
    var detail = contextDetailFromLegacyLink(trigger, href);
    if (detail === null) {
      return;
    }
    event.preventDefault();
    applyLexPageContext(detail, { open: true });
    var prefill = isExplicitTrigger && String(trigger.dataset.lexPrefill || '').trim();
    if (prefill && input && !input.value.trim()) {
      input.value = prefill.slice(0, 500);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }

  function bindEvents() {
    fab.addEventListener('click', toggle);
    fab.addEventListener('pointerdown', startFabDrag);
    window.addEventListener('iusentra:lex-context', function (event) {
      applyLexPageContext(event && event.detail ? event.detail : {}, { open: false });
    });
    window.addEventListener('iusentra:open-floating-lex', function (event) {
      applyLexPageContext(agendaCaseContext(
        event && event.detail ? event.detail : readExternalLexContext() || {}
      ), { open: true });
    });
    window.addEventListener('iusentra:lex-voice-status', updateVoiceUi);
    document.addEventListener('click', openFloatingLexFromLegacyLink);
    sendButton.addEventListener('click', send);
    query('pct-ai-close').addEventListener('click', closeAssistant);
    query('pct-ai-clear').addEventListener('click', clearHistory);
    query('pct-ai-reset-position').addEventListener('click', resetPosition);
    if (fullscreenButton) {
      fullscreenButton.addEventListener('click', toggleFullscreen);
    }
    if (exportButton) {
      exportButton.addEventListener('click', function () {
        var docs = documentsHelper();
        if (!docs) {
          return;
        }
        docs.triggerDownload({
          history: state.history,
          attachments: state.attachments,
          contextLabel: ctx && !ctx.hidden && ctxLabel ? ctxLabel.textContent : '',
        });
        setStatus('Riepilogo conversazione scaricato.');
      });
    }
    if (uploadInput) {
      uploadInput.addEventListener('change', handleUpload);
    }
    if (freeWebButton) {
      freeWebButton.addEventListener('click', function () {
        setFreeWebEnabled(!state.freeWebEnabled);
      });
    }
    if (attachmentsShelf && documentsHelper()) {
      documentsHelper().bindShelfRemoval(attachmentsShelf, removeAttachment);
    }
    if (presetsShelf) {
      presetsShelf.addEventListener('click', function (event) {
        var presetButton = event.target.closest('[data-lex-preset]');
        if (!presetButton) {
          return;
        }
        runPreset(presetButton.getAttribute('data-lex-preset'));
      });
    }
    if (messages) {
      messages.addEventListener('click', function (event) {
        var importCalendario = event.target.closest('[data-lex-import-calendario]');
        if (importCalendario) {
          apriAnteprimaCalendario(importCalendario.getAttribute('data-lex-import-calendario') || '');
          return;
        }
        var formButton = event.target.closest('[data-lex-fascicolo-form]');
        if (formButton) {
          var formHref = formButton.getAttribute('data-lex-fascicolo-form') || '';
          if (/^\/fascicoli\/nuovo\?[^#]+$/.test(formHref)) window.location.assign(formHref);
          return;
        }
        var actionButton = event.target.closest('[data-lex-action]');
        if (actionButton && input) {
          if (state.streaming) {
            return;
          }
          state.queryContinuation = actionButton.getAttribute('data-lex-query-continuation') || null;
          var preservedComposer = state.queryContinuation ? input.value : null;
          input.value = String(actionButton.getAttribute('data-lex-action') || '').trim();
          autoResize();
          send();
          if (preservedComposer !== null) {
            input.value = preservedComposer;
            autoResize();
          }
          return;
        }
        var openButton = event.target.closest('[data-generated-open-editor]');
        var button = event.target.closest('[data-generated-download]');
        var docs = documentsHelper();
        if ((!openButton && !button) || !docs) {
          return;
        }
        var bubble = (openButton || button).closest('.pct-ai-bubble');
        var payload = bubble && bubble._generatedDocument;
        if (!payload) {
          return;
        }
        if (openButton && docs.openGeneratedInEditor) {
          setStatus('Apro la bozza nell\'editor professionale...');
          docs.openGeneratedInEditor(payload)
            .then(function () {
              setStatus('Bozza aperta nell\'editor professionale.');
            })
            .catch(function (error) {
              setStatus('Apertura nell\'editor non riuscita: ' + String((error && error.message) || 'errore sconosciuto'));
            });
          return;
        }
        if (!button) {
          return;
        }
        var format = String(button.getAttribute('data-generated-download') || '');
        if (format === 'md' && docs.downloadGeneratedMarkdown) {
          docs.downloadGeneratedMarkdown(payload);
          setStatus('Documento Markdown generato da Lex scaricato.');
          return;
        }
        if (format === 'docx' && payload.editorImportUrl && docs.openGeneratedInEditor) {
          setStatus('Apro la risposta nell\'editor professionale...');
          docs.openGeneratedInEditor(payload)
            .then(function () {
              setStatus('Risposta aperta nell\'editor professionale.');
            })
            .catch(function (error) {
              setStatus('Apertura nell\'editor non riuscita: ' + String((error && error.message) || 'errore sconosciuto'));
            });
          return;
        }
        if (format === 'docx' && docs.downloadGeneratedDocx) {
          setStatus('Lex sta preparando il documento Word...');
          docs.downloadGeneratedDocx(payload)
            .then(function () {
              setStatus('Documento Word generato da Lex scaricato.');
            })
            .catch(function (error) {
              setStatus('Export Word non riuscito: ' + String((error && error.message) || 'errore sconosciuto'));
            });
        }
      });
    }
    if (voiceToggleButton) {
      voiceToggleButton.addEventListener('click', function () {
        state.voiceReplyEnabled = !state.voiceReplyEnabled;
        if (!state.voiceReplyEnabled && voiceHelper()) {
          voiceHelper().cancelSpeech();
        }
        saveVoicePreference();
        updateVoiceUi();
        setStatus(state.voiceReplyEnabled ? 'Risposta vocale attivata.' : 'Risposta vocale disattivata.');
      });
    }
    if (micButton) {
      micButton.addEventListener('click', function () {
        var voice = voiceHelper();
        if (!voice || !voice.supportsRecognition || !voice.supportsRecognition()) {
          setStatus('Dettatura vocale non disponibile in questa sessione.');
          return;
        }
        if (state.listening) {
          voice.stopListening();
          state.listening = false;
          updateVoiceUi();
          setStatus('Dettatura interrotta.');
          return;
        }
        setStatus('Controllo microfono Lex...');
        voice.startListening({
          lang: 'it-IT',
          silenceMs: 3000,
          onStart: function () {
            state.listening = true;
            updateVoiceUi();
            setStatus('Lex sta ascoltando la tua richiesta...');
          },
          onTranscript: function (transcript) {
            if (input) {
              input.value = transcript || '';
              autoResize();
            }
          },
        }).then(function (finalText) {
          state.listening = false;
          updateVoiceUi();
          if (finalText && input) {
            input.value = finalText;
            autoResize();
            send();
          } else {
            setStatus('Nessun testo vocale rilevato.');
          }
        }).catch(function (error) {
          state.listening = false;
          updateVoiceUi();
          setStatus(String((error && error.message) || 'Riconoscimento vocale non disponibile.'));
        });
      });
    }

    input.addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        send();
      }
    });
    input.addEventListener('input', autoResize);

    if (dragHandle) {
      dragHandle.addEventListener('pointerdown', startDrag);
    }
    if (resizeHandle) {
      resizeHandle.addEventListener('pointerdown', startResize);
    }

    window.addEventListener('resize', function () {
      var reading = captureConversationScroll();
      if (state.open && !isDesktop()) {
        setFullscreen(true, { persist: false, silent: true });
      } else {
        restorePosition();
      }
      if (reading && reading.followLatest) scrollBottom();
      else if (reading) messages.scrollTop = reading.top;
    });
    window.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && state.fullscreen) {
        setFullscreen(false, { silent: true });
      }
    });
  }

  function initContext() {
    var match = window.location.pathname.match(/\/fascicoli\/([^/]+)/);
    state.fascId = (match && match[1]) || window.pctAiFascicoloId || null;
    var externalContext = readExternalLexContext();
    applyLexPageContext(externalContext || {
      context: state.fascId ? 'fascicolo' : '',
      pagePath: window.location.pathname,
    }, { open: false });
    if (state.fascId && ctx && ctxLabel) {
      ctx.hidden = false;
      ctxLabel.textContent = 'Contesto fascicolo attivo';
      ctx.classList.remove('pct-ai-ctx--overview');
      saveConversationMemory();
    }
  }

  var avviato = false;
  var osservatoreWidget = null;

  function init() {
    // Una sola volta: il widget React (LexWidget) può arrivare dopo il DOMContentLoaded.
    if (avviato) return;
    widget = query('pct-ai-widget');
    panel = query('pct-ai-panel');
    fab = query('pct-ai-fab');
    input = query('pct-ai-input');
    sendButton = query('pct-ai-send');
    statusBar = query('pct-ai-status');
    messages = query('pct-ai-messages');
    // Lo scroll è governato dalla lettura, non dall’ancoraggio dei nodi sostituiti.
    if (messages) messages.style.overflowAnchor = 'none';
    ctx = query('pct-ai-ctx');
    ctxLabel = query('pct-ai-ctx-label');
    badge = query('pct-ai-model-badge');
    voiceBadge = query('pct-ai-voice-badge');
    uploadInput = query('pct-ai-upload');
    attachmentsShelf = query('pct-ai-attachments');
    presetsShelf = query('pct-ai-presets');
    exportButton = query('pct-ai-export');
    fullscreenButton = query('pct-ai-fullscreen');
    micButton = query('pct-ai-mic');
    freeWebButton = query('pct-ai-free-web');
    voiceToggleButton = query('pct-ai-voice-toggle');
    resizeHandle = query('pct-ai-resize-handle');
    dragHandle = query('pct-ai-header');

    if (!widget || !panel || !fab || !input || !sendButton) {
      return;
    }
    avviato = true;

    storageKey = widget.dataset.storageKey || STORAGE_FALLBACK;
    bridgeConfig = browserBridge() ? browserBridge().rootConfig(widget) : null;
    var prefs = loadVoicePreference();
    if (prefs && typeof prefs.voiceReplyEnabled === 'boolean') {
      state.voiceReplyEnabled = prefs.voiceReplyEnabled;
    }
    if (prefs && typeof prefs.voiceProfileId === 'string') {
      state.voiceProfileId = prefs.voiceProfileId || 'lex-it-professional';
    }
    if (prefs && typeof prefs.voiceQuality === 'string') {
      state.voiceQuality = prefs.voiceQuality || 'balanced';
    }

    bindEvents();
    restorePosition();
    restoreConversationMemory();
    initContext();
    renderConversation();
    renderAttachments();
    renderPresetPills();
    if (!state.sessionId) {
      state.sessionId = generateSessionId();
    }
    if (!state.history.length && !state.attachments.length) {
      setStatus('Assistente pronto.');
    } else {
      setStatus('Sessione ripristinata.');
    }
    updateVoiceUi();
    updateFreeWebUi();
    if (voiceHelper() && voiceHelper().preloadSpeechEngine) {
      voiceHelper().preloadSpeechEngine().then(updateVoiceUi).catch(updateVoiceUi);
    }
  }

  function initQuandoWidgetDisponibile() {
    init();
    if (avviato && osservatoreWidget) {
      osservatoreWidget.disconnect();
      osservatoreWidget = null;
      return;
    }
    if (avviato || osservatoreWidget || typeof MutationObserver === 'undefined') {
      return;
    }
    // Nelle pagine React il componente può essere montato dopo il caricamento del
    // controllore. L'osservatore rende l'avvio indipendente dall'ordine fra script,
    // import dinamico ed effetto React; viene rimosso appena il widget è pronto.
    osservatoreWidget = new MutationObserver(function () {
      init();
      if (avviato && osservatoreWidget) {
        osservatoreWidget.disconnect();
        osservatoreWidget = null;
      }
    });
    osservatoreWidget.observe(document.documentElement, { childList: true, subtree: true });
  }

  if (window.__IUSENTRA_LEX_TEST_HOOKS__) {
    window.IusentraLexAssistantTestHooks = {
      renderMarkdown: renderMarkdown,
      renderInlineMarkdown: renderInlineMarkdown,
      buildAnswerHtml: buildAnswerHtml,
      sanitizeLexAnswer: sanitizeLexAnswer,
      normalizeLegalDraftLayout: normalizeLegalDraftLayout,
      looksLikeLegalDraft: looksLikeLegalDraft,
      formatReflectionDuration: formatReflectionDuration,
      buildThinkingBubbleHtml: buildThinkingBubbleHtml,
      buildChatRequestPayload: buildChatRequestPayload,
      publicPageRequestHint: publicPageRequestHint,
      renderLexMessageRenderer: renderLexMessageRenderer,
      normalizeLexActiveContext: normalizeLexActiveContext,
      currentActiveContextPayload: currentActiveContextPayload,
      resolveConversationFocus: resolveConversationFocus,
      agendaCaseContext: agendaCaseContext,
      setFreeWebEnabled: setFreeWebEnabled,
      sendLocalForTest: sendLocal,
      renderThinkingForTest: function () {
        state.thinking = { active: true, question: "Domanda controllata", startedAt: Date.now(), stage: 0, receivedFirstToken: false };
        renderThinkingStatus();
        state.thinking = null;
      },
      publicAnswerMemory: publicAnswerMemory,
      answerStateMemory: answerStateMemory,
      conversationEntryPayload: conversationEntryPayload,
      historyForTest: function () { return state.history.slice(); },
      setRequestElementsForTest: function (elements) {
        widget = elements.widget;
        messages = elements.messages;
        statusBar = elements.status;
        state.currentBubble = elements.bubble;
        state.streaming = true;
      },
      setAttachmentsForTest: function (attachments) {
        state.attachments = Array.isArray(attachments) ? attachments.slice(0, 4) : [];
      },
      setQueryContinuationForTest: function (token) {
        state.queryContinuation = token;
      },
    };
  }

  window.IusentraLexUnifiedChat = {
    open: function (config) {
      applyLexPageContext(config || readExternalLexContext() || {}, { open: true });
    },
    close: closeAssistant,
    setContext: function (config) {
      applyLexPageContext(config || {}, { open: false });
    },
    reset: clearHistory,
    renderPayload: buildAnswerHtml,
  };

  window.pctAI = {
    init: init,
    toggle: toggle,
    send: send,
    clearHistory: clearHistory,
    resetPosition: resetPosition,
    toggleFullscreen: toggleFullscreen,
  };

  document.addEventListener('DOMContentLoaded', initQuandoWidgetDisponibile);
  // Widget montato da React (pagine dello studio): avvio anche dopo il caricamento del documento.
  window.addEventListener('iusentra:lex-widget-montato', initQuandoWidgetDisponibile);
  if (document.readyState !== 'loading') initQuandoWidgetDisponibile();
})();

