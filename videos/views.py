from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.contrib import messages
from django.conf import settings
from django.shortcuts import render
from django.db.models import Sum
from django.core.paginator import Paginator
# Google API Client
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from django.shortcuts import render, get_object_or_404
from .models import Video  # Asegúrate de que tu modelo se llame Video
import os
from datetime import datetime

from .models import Video

def inicio(request):
    """Dashboard principal con videos destacados"""
    
    videos = Video.objects.all().order_by('-fecha_publicacion')[:12]
    
    contexto = {
        'videos': videos,
        'total_videos': Video.objects.count(),
        'total_views': sum(v.vistas for v in videos),
        'total_likes': sum(v.likes for v in videos),
    }
    
    return render(request, 'videos/inicio.html', contexto)


def oauth_autorize(request):
    """Redirige a Google OAuth para autorización"""
    
    flow = Flow.from_client_secrets_file(
        'client_secrets.json',
        scopes=settings.YOUTUBE_SCOPES,
        redirect_uri=settings.GOOGLE_REDIRECT_URI
    )
    
    authorization_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true'
    )
    
    request.session['oauth_state'] = state
    
    return redirect(authorization_url)

@login_required
def oauth_callback(request):
    """Recibe código de autorización y obtiene tokens"""
    state = request.session.get('oauth_state')
    try:
        flow = Flow.from_client_secrets_file(
            'client_secrets.json',
            scopes=settings.YOUTUBE_SCOPES,
            state=state,
            redirect_uri=settings.GOOGLE_REDIRECT_URI
        )
        flow.fetch_token(authorization_response=request.build_absolute_uri())
        credentials = flow.credentials
        # Guardar tokens en sesión (o BD)
        request.session['youtube_credentials'] = {
            'token': credentials.token,
            'refresh_token': credentials.refresh_token,
            'token_uri': credentials.token_uri,
            'client_id': credentials.client_id,
            'client_secret': credentials.client_secret,
        }
        messages.success(request, '✅ Conectado con YouTube')
        return redirect('videos:inicio')
    except Exception as e:
        messages.error(request, f'❌ Error OAuth: {e}')
        return redirect('videos:inicio')

def buscar_videos(request):
    """Busca videos en YouTube por palabra clave"""
    
    query = request.GET.get('q', '')
    resultados = []
    
    if query:
        youtube = build(
            settings.YOUTUBE_API_SERVICE_NAME,
            settings.YOUTUBE_API_VERSION,
            developerKey=settings.YOUTUBE_API_KEY
        )
        
        search_response = youtube.search().list(
            q=query,
            part='id,snippet',
            type='video',
            maxResults=20
        ).execute()
        
        resultados = search_response.get('items', [])
    
    return render(request, 'videos/buscar.html', {
        'query': query,
        'resultados': resultados
    })

#@login_required
def procesar_subida(request):
    """Sube video a YouTube usando OAuth del usuario"""
    
    if request.method == 'POST':
        try:
            # Obtener credenciales de la sesión
            creds_data = request.session.get('youtube_credentials')
            credentials = Credentials(**creds_data)
            youtube = build('youtube', 'v3', credentials=credentials)
            
            # Obtener datos del formulario
            video_file = request.FILES['video']
            titulo = request.POST.get('titulo')
            descripcion = request.POST.get('descripcion')
            
            # Guardar temporalmente
            temp_path = f'/tmp/{video_file.name}'
            with open(temp_path, 'wb') as f:
                for chunk in video_file.chunks():
                    f.write(chunk)
            
            # Metadata del video
            body = {
                'snippet': {
                    'title': titulo,
                    'description': descripcion,
                    'categoryId': '27'  # Education
                },
                'status': {'privacyStatus': 'private'}
            }
            
            media = MediaFileUpload(temp_path, resumable=True)
            
            request_upload = youtube.videos().insert(
                part='snippet,status',
                body=body,
                media_body=media
            )
            
            response = request_upload.execute()
            
            os.remove(temp_path)

            # NUEVO: Guardar el video en tu base de datos local para que aparezca en Mis Videos
            Video.objects.create(
                youtube_id=response['id'],
                titulo=titulo,
                descripcion=descripcion,
                url_video=f"https://www.youtube.com/watch?v={response['id']}",
                url_thumbnail=f"https://img.youtube.com/vi/{response['id']}/mqdefault.jpg", # Thumbnail genérica
                canal_nombre="Mi Canal", # O puedes obtenerlo de la respuesta de la API
                fecha_publicacion=timezone.now(),
                agregado_por=request.user,
                categoria='programacion' # O la que elijas por defecto
            )
            os.remove(temp_path)
            messages.success(request, f'✅ Video subido y guardado localmente: {response["id"]}')

            messages.success(request, f'✅ Video subido: {response["id"]}')
            return redirect('videos:mis_videos')
            
        except Exception as e:
            messages.error(request, f'❌ Error: {e}')
    
    return render(request, 'videos/subir_video.html')   


def detalle_video(request, video_id):
    # Buscamos usando el campo youtube_id de tu modelo
    video = get_object_or_404(Video, youtube_id=video_id)
    
    return render(request, 'videos/detalle_video.html', {
        'video': video
    })


    
def mis_videos(request):
    # Obtenemos los videos ordenados (tu Meta ya lo hace, pero esto lo asegura)
    query_set = Video.objects.all()

    # Filtro de búsqueda por título
    query_busqueda = request.GET.get('buscar')
    if query_busqueda:
        query_set = query_set.filter(titulo__icontains=query_busqueda)

    # Filtro por categoría (usando tus choices)
    categoria_filtro = request.GET.get('categoria')
    if categoria_filtro:
        query_set = query_set.filter(categoria=categoria_filtro)

    # Cálculo de totales para los cuadros de arriba
    totales = query_set.aggregate(
        total_vistas=Sum('vistas'),
        total_likes=Sum('likes'),
        total_comentarios=Sum('comentarios')
    )

    # Paginación de 10 en 10
    paginator = Paginator(query_set, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'videos/mis_videos.html', {
        'videos': page_obj,
        'total_views': totales['total_vistas'] or 0,
        'total_likes': totales['total_likes'] or 0,
        'total_comments': totales['total_comentarios'] or 0,
    })


#@login_required
def subir_video(request):
    """Simplemente muestra el formulario de subida"""
    return render(request, 'videos/subir_video.html')
