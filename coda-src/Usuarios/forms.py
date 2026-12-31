from typing import Any, Mapping
from django import forms
from django.conf import settings
from django.utils import timezone
from django.core.files.base import File
from django.db.models.base import Model
from django.forms.utils import ErrorList
from .models import Tutor, Alumno, Cordinador, Usuario, Documento, HorarioTutor, TrayectoriaVersion
from .constants import ALUMNO, TUTOR, COORDINADOR, CODA, CARRERAS, ESTADOS_ALUMNO, SEXOS
from django.contrib.auth.forms import UserCreationForm
from .imagenes import validar_imagen

ACCEPT_IMAGENES = 'image/jpeg,image/png,image/webp,image/heic,image/heif,image/avif,.heic,.heif,.avif'


class PerfilTutorForm(forms.ModelForm):
    """Datos que un tutor puede modificar en su propio perfil."""

    class Meta:
        model = Tutor
        fields = ["cubiculo", "foto"]
        widgets = {
            "cubiculo": forms.TextInput(attrs={"class": "form-control"}),
            "foto": forms.FileInput(attrs={
                "class": "form-control", "accept": ACCEPT_IMAGENES,
            }),
        }
        help_texts = {"foto": "Opcional. JPG, PNG, WebP, HEIC o AVIF, máximo 5 MB."}

    def clean_foto(self):
        foto = self.cleaned_data.get("foto")
        if foto and "foto" in self.files:
            if foto.size > 5 * 1024 * 1024:
                raise forms.ValidationError("La imagen no debe superar los 5 MB.")
            validar_imagen(foto)
        return foto

class AvatarUploadForm(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ['foto']
        widgets = {
            'foto': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': ACCEPT_IMAGENES,
            }),
        }

    def clean_foto(self):
        foto = self.cleaned_data.get('foto')
        if not foto:
            raise forms.ValidationError('Selecciona una imagen.')

        max_size = int(getattr(settings, 'AVATAR_MAX_UPLOAD_SIZE', 5 * 1024 * 1024))
        if foto.size > max_size:
            raise forms.ValidationError('La imagen no debe superar los 5 MB.')
        validar_imagen(foto)
        return foto


class HorarioTutorForm(forms.ModelForm):
    """Formulario para crear o actualizar un horario de tutor."""
    class Meta:
        model = HorarioTutor
        fields = ["dia_semana", "hora_inicio", "hora_fin"]

        widgets = {
            "dia_semana": forms.Select(attrs={"class": "form-select"}),
            "hora_inicio": forms.TimeInput(attrs={"type": "time", "class": "form-control"}),
            "hora_fin": forms.TimeInput(attrs={"type": "time", "class": "form-control"}),
        }


class FormUsuario(UserCreationForm):
    class Meta:
        model = Usuario
        fields = ['matricula', 'email', 'correo_personal']

class FormTutor(FormUsuario):
    sexo = forms.ChoiceField(choices=SEXOS)

    class Meta:
        model = Tutor
        fields = ['first_name', 'second_last_name' ,'last_name', 'sexo','matricula', 'email', 'correo_personal', 'cubiculo', 'coordinacion', 'password1', 'password2', 'es_coordinador']
    pass

    def save(self, commit=True):
        user = super().save(commit=False)

        # Asegúrate de que es un tutor
        user.rol = [TUTOR]

        if commit:
            user.save()
        return user

class FormCordinador(FormUsuario):
    sexo = forms.ChoiceField(choices=SEXOS)
    
    class Meta:
        model = Cordinador
        fields = ['first_name', 'last_name' ,'second_last_name', 'sexo', 'matricula', 'email', 'correo_personal', 'cubiculo', 'coordinacion', 'password1', 'password2', 'es_tutor']
    pass

    def save(self, commit=True):
        user = super().save(commit=False)

        # Asegúrate de que es un coordinador
        user.rol = [COORDINADOR]
        user.sexo = self.cleaned_data['sexo']  # <- Aquí está el fix


        if commit:
            user.save()
        return user


class FormAlumno(FormUsuario):
    carrera = forms.ChoiceField(choices=CARRERAS)
    tutor_asignado = forms.ModelChoiceField(queryset=Tutor.objects.all().order_by('coordinacion', 'matricula'), empty_label="Seleccione tutor", )
    estado = forms.ChoiceField(choices=ESTADOS_ALUMNO)
    trimestre_ingreso = forms.CharField(max_length=30)
    rfc = forms.CharField(max_length=30)
    sexo = forms.TypedChoiceField(choices=SEXOS, required=False, empty_value=None)

    class Meta:
        model = Alumno
        fields = ['first_name', 'last_name', 'matricula', 'email', 'correo_personal', 'carrera', 'tutor_asignado', 'password1', 'password2',
                  'second_last_name', 'rfc', 'sexo', 'trimestre_ingreso', 'estado']
    pass

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # se crea un dict para lookup
        coordinacion_dict = dict(CARRERAS);

        # muestra el nombre completo del tutor en lugar de la matricula.
        self.fields['tutor_asignado'].label_from_instance = lambda obj: (
            f"{obj.matricula} - {obj.nombre_completo} | {obj.coordinacion}"
        )

    def save(self, commit=True):
        user = super().save(commit=False)

        # Asegúrate de que es un alumno
        user.rol = [ALUMNO]

        if commit:
            user.save()
        return user

class ImportAlumnosForm(forms.Form):
    archivo = forms.FileField(
        label="Seleccionar archivo",
        required=True,
        widget=forms.ClearableFileInput(attrs={"accept": ".xls,.xlsx,.csv"}),
    )

class DocumentoForm(forms.ModelForm):
    tipo = forms.ChoiceField(choices=[('', 'Selecciona el tipo de documento')] + Documento.TIPOS, label='Tipo de plantilla')

    class Meta:
        model = Documento
        fields = ['nombre', 'tipo', 'archivo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'archivo': forms.FileInput(attrs={'class': 'form-control', 'accept': '.docx'}),
        }

    def clean(self):
        datos = super().clean()
        if self.instance.es_sistema:
            raise forms.ValidationError('Las plantillas del sistema son de solo lectura.')
        tipo, archivo = datos.get('tipo'), datos.get('archivo')
        if self.instance.pk and self.instance.activa:
            original = Documento.objects.get(pk=self.instance.pk)
            if tipo != original.tipo:
                self.add_error('tipo', 'Primero activa otra plantilla del tipo actual antes de cambiar esta clasificación.')
        if tipo and archivo:
            from .services.plantillas_documentos import validar_archivo
            try:
                validar_archivo(archivo, tipo)
            except forms.ValidationError as error:
                self.add_error('archivo', error)
        return datos


class TrayectoriaUploadForm(forms.ModelForm):
    class Meta:
        model = TrayectoriaVersion
        fields = ['archivo']
        widgets = {
            'archivo': forms.FileInput(attrs={
                'class': 'form-control',
                'accept': 'application/pdf,.pdf',
            }),
        }

    def clean_archivo(self):
        archivo = self.cleaned_data.get('archivo')
        if not archivo:
            raise forms.ValidationError('Selecciona un archivo PDF.')

        max_size = int(getattr(settings, 'TRAYECTORIA_MAX_UPLOAD_SIZE', 100 * 1024 * 1024))
        if archivo.size > max_size:
            raise forms.ValidationError('El PDF excede el tamaño máximo permitido.')
        if not archivo.name.lower().endswith('.pdf'):
            raise forms.ValidationError('Solo se permiten archivos PDF.')

        header = archivo.read(1024)
        archivo.seek(0)
        if b'%PDF-' not in header:
            raise forms.ValidationError('El archivo no tiene un encabezado PDF válido.')

        return archivo

# Este formulario es para editar un usuario tipo alumno
class FormAlumnoUpdate(forms.ModelForm):
    carrera = forms.ChoiceField(choices=CARRERAS)
    # la matrícula es un campo importante que guarda relaciones con otras tablas, por tanto, no se permite su edición.
    matricula = forms.CharField(widget=forms.TextInput(attrs={'readonly': 'readonly'}))
    tutor_asignado = forms.ModelChoiceField(
        queryset=Tutor.objects.all().order_by('coordinacion', 'matricula'),
        empty_label="Seleccione tutor"
    )
    estado = forms.ChoiceField(choices=ESTADOS_ALUMNO)
    trimestre_ingreso = forms.CharField(max_length=30)
    rfc = forms.CharField()
    sexo = forms.TypedChoiceField(choices=SEXOS, required=False, empty_value=None)

    class Meta:
        model = Alumno
        fields = [
            'first_name', 'last_name', 'second_last_name', 'matricula', 'email',
            'correo_personal', 'carrera', 'tutor_asignado', 'rfc', 'sexo', 'trimestre_ingreso',
            'estado'
        ]

    def __init__(self, *args, **kwargs):
        super().__init__( *args, **kwargs)
        self.fields['tutor_asignado'].label_from_instance = lambda obj: (
            f"{obj.matricula} - {obj.nombre_completo} | {obj.coordinacion}"
        )

    def clean_sexo(self):
        if self.add_prefix('sexo') not in self.data:
            return self.instance.sexo
        return self.cleaned_data['sexo']

class FormVerAlumnos(forms.Form):
    trimestre_ingreso = forms.ChoiceField(required=False, label="Trimestre de ingreso")
    carrera = forms.ChoiceField(
        choices=[('', 'Todas las carreras')] + CARRERAS[1:],
        required=False,
        label="Carrera"
    )
    estado = forms.ChoiceField(
        choices=[('', 'Todos los estados')] + ESTADOS_ALUMNO[1:],
        required=False,
        label="Estado"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['trimestre_ingreso'].choices = [('', 'Todos los trimestres')] + [
            (f'{anio % 100:02d}-{periodo}', f'{anio % 100:02d}-{periodo}')
            for anio in range(timezone.localdate().year, 2004, -1)
            for periodo in ('O', 'P')
        ]
