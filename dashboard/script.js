document.addEventListener('DOMContentLoaded', function() {
    const searchInput = document.getElementById('palabrasClave');
    const resultsDiv = document.getElementById('resultadoBusqueda');
    const menuButton = document.getElementById('menu-button');
    const menuDropdown = document.getElementById('menu-dropdown');
    const oldForm = document.getElementById('buscador');
    const modalOverlay = document.getElementById('modal-overlay');
    const modalContainer = document.getElementById('modal-container');
    const modalContent = document.getElementById('modal-content');
    const modalCloseBtn = document.getElementById('modal-close-btn');

    let allArticles = [];
    let summaryCache = {}; // Simple client-side cache for summaries

    // --- 1. Fetch all articles on page load ---
    async function loadArticles() {
        resultsDiv.innerHTML = '<p style="color:var(--muted);">Loading articles...</p>';
        try {
            const response = await fetch('/api/articles');
            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }
            allArticles = await response.json();
            renderResults(allArticles);
        } catch (error) {
            console.error('Error loading articles:', error);
            resultsDiv.innerHTML = '<p style="color:#f87171;">Error al cargar los artículos. Intenta recargar la página.</p>';
        }
    }

    // --- 2. Render a list of articles ---
    function renderResults(articles) {
        if (articles.length === 0) {
            resultsDiv.innerHTML = '<p style="color:var(--muted);">No se encontraron artículos que coincidan con tu búsqueda.</p>';
            return;
        }

        const articlesHtml = articles.map((article, index) => `
            <div class="result-card" data-index="${index}" data-url="${article.link}">
                <h3>${article.title}</h3>
                <p class="author">Author: ${article.author || 'No disponible'}</p>
                <p class="year">Age: ${article.year || 'No disponible'}</p>
                <div class="summary-controls">
                    <button class="card-button" data-action="summary" data-url="${article.link}">Summary</button>
                    <button class="card-button" data-action="gap" data-url="${article.link}">Void</button>
                    <a href="${article.link}" target="_blank" rel="noopener noreferrer" class="card-button-link">Article Link</a>
                </div>
                <div class="summary-content" style="display: none;"></div>
            </div>
        `).join('');

        resultsDiv.innerHTML = `<div class="results-grid">${articlesHtml}</div>`;
        addCardHoverEffects();
    }

    // --- 3. Handle live search/filtering ---
    searchInput.addEventListener('input', () => {
        const query = searchInput.value.toLowerCase().trim();
        if (!query) {
            renderResults(allArticles);
            return;
        }

        const filteredArticles = allArticles.filter(article => {
            const title = article.title ? article.title.toLowerCase() : '';
            const author = article.author ? article.author.toLowerCase() : '';
            const year = article.year ? article.year.toString() : '';
            return title.includes(query) || author.includes(query) || year.includes(query);
        });

        renderResults(filteredArticles);
    });

    // --- 4. Handle "Ver Resumen" clicks (event delegation) ---
    resultsDiv.addEventListener('click', async (e) => {
        // Solo actuar sobre los botones con data-action
        if (e.target.classList.contains('card-button') && e.target.dataset.action) {
            const button = e.target;
            const action = button.dataset.action;
            const url = button.dataset.url;

            if (!url || !action) return;

            let endpoint = '';
            let modalTitle = '';
            let loadingText = '';
            let resultKey = '';

            if (action === 'summary') {
                endpoint = `/api/summary?url=${encodeURIComponent(url)}&mode=abstractive`;
                modalTitle = 'BioBot is thinking...';
                loadingText = 'The IA is thinking about your article...';
                resultKey = 'summary';
            } else if (action === 'gap') {
                endpoint = `/api/research-gap?url=${encodeURIComponent(url)}`;
                modalTitle = 'Analizing Void...';
                loadingText = 'The IA is thinking about your article...';
                resultKey = 'research_gap';
            } else {
                return; // No action matched
            }

            // Open modal and show loader
            openModal();
            modalContent.innerHTML = `
                <h2>${modalTitle}</h2>
                <div class="loader-container"><div class="loader-text">${loadingText}</div></div>
            `;

            try {
                const response = await fetch(endpoint);
                if (!response.ok) {
                    const errData = await response.json();
                    throw new Error(errData.error || `Error del servidor: ${response.status}`);
                }
                const data = await response.json();
                const resultText = data[resultKey];
                
                if (resultText) {
                    modalContent.innerHTML = `
                        <h2>${action === 'summary' ? 'Summary' : 'Void Completed'}</h2>
                        <p>${resultText.replace(/\n/g, '<br>')}</p>
                    `;
                } else {
                     modalContent.innerHTML = `
                        <h2>Analysis Completed</h2>
                        <p style="color:var(--warning);">La IA no pudo completar esta tarea. Es posible que el contenido no sea accesible o no contenga la información buscada.</p>
                    `;
                }

            } catch (error) {
                console.error(`Error fetching AI result for action '${action}':`, error);
                modalContent.innerHTML = `
                    <h2>Error en el Análisis</h2>
                    <p style="color:var(--danger);">No se pudo completar la solicitud. ${error.message}</p>
                `;
            }
        }
    });
    
    // --- 5. Add 3D hover effects to cards ---
    function addCardHoverEffects() {
        const cards = document.querySelectorAll('.result-card');
        cards.forEach(card => {
            card.addEventListener('mousemove', (e) => {
                const rect = card.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;
                
                const centerX = rect.width / 2;
                const centerY = rect.height / 2;
                
                const rotateX = (y - centerY) / 20; // Inclinación vertical
                const rotateY = (centerX - x) / 20; // Inclinación horizontal

                card.style.transform = `rotateX(${rotateX}deg) rotateY(${rotateY}deg) scale(1.03)`;
                card.style.setProperty('--x', `${x}px`);
                card.style.setProperty('--y', `${y}px`);
            });

            card.addEventListener('mouseleave', () => {
                card.style.transform = 'rotateX(0) rotateY(0) scale(1)';
            });
        });
    }

    // --- 6. Menu Toggle Logic ---
    if (menuButton && menuDropdown) {
        menuButton.addEventListener('click', function(event) {
            event.stopPropagation();
            menuDropdown.classList.toggle('show');
        });

        document.addEventListener('click', function(event) {
            if (!menuDropdown.contains(event.target) && !menuButton.contains(event.target)) {
                menuDropdown.classList.remove('show');
            }
        });
    }

    // --- 7. Modal Logic ---
    function openModal() {
        modalOverlay.classList.add('show');
    }

    function closeModal() {
        modalOverlay.classList.remove('show');
    }

    modalCloseBtn.addEventListener('click', closeModal);
    modalOverlay.addEventListener('click', (e) => {
        if (e.target === modalOverlay) {
            closeModal();
        }
    });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && modalOverlay.classList.contains('show')) {
            closeModal();
        }
    });

    // --- Cleanup and Initialization ---
    // Remove old form submission logic
    if (oldForm) {
        oldForm.addEventListener('submit', (e) => e.preventDefault());
        const searchButton = oldForm.querySelector('button');
        if(searchButton) {
            searchButton.style.display = 'none'; // Hide the now-redundant search button
        }
    }

    // Find and hide the dynamically added "Analizar títulos comunes" button
    // We need to wait a bit for the old script to potentially add it.
    setTimeout(() => {
        const analyzeBtn = Array.from(document.querySelectorAll('button')).find(btn => btn.textContent === 'Analizar títulos comunes');
        if (analyzeBtn) {
            analyzeBtn.style.display = 'none';
        }
    }, 100);

    // Initial load
    loadArticles();
});
