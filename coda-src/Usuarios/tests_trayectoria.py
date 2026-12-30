import hashlib
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.utils import timezone
from django.urls import reverse

from Usuarios.constants import ALUMNO, TUTOR
from Usuarios.models import Alumno, Tutor, TrayectoriaVersion
from Tutorias.models import HistorialCambioTutoria, Tutoria


@override_settings(DEFAULT_FILE_STORAGE='custom_storages.PrivateFileSystemStorage')
class TrayectoriaBackendTests(TestCase):
    pdf = b'%PDF-1.4\ncontenido de prueba\n%%EOF'

    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

        self.tutor = Tutor.objects.create_user(
            email='trayectoria.tutor@example.com',
            matricula='TUTTRAJ001',
            password='password123',
            rol=[TUTOR],
            coordinacion='COM',
        )
        self.otro_tutor = Tutor.objects.create_user(
            email='trayectoria.otro@example.com',
            matricula='TUTTRAJ002',
            password='password123',
            rol=[TUTOR],
            coordinacion='COM',
        )
        self.alumno = Alumno.objects.create_user(
            email='trayectoria.alumno@example.com',
            matricula='ALUTRAJ001',
            password='password123',
            rol=[ALUMNO],
            carrera='COM',
            tutor_asignado=self.tutor,
        )
        self.otro_alumno = Alumno.objects.create_user(
            email='trayectoria.otro-alumno@example.com',
            matricula='ALUTRAJ002',
            password='password123',
            rol=[ALUMNO],
            carrera='COM',
            tutor_asignado=self.otro_tutor,
        )
        self.url_subir = reverse('subir-trayectoria', kwargs={'pk': self.alumno.pk})
        self.url_ver = reverse('ver-trayectoria', kwargs={'pk': self.alumno.pk})

    def _archivo_pdf(self, nombre='historial.pdf', contenido=None):
        return SimpleUploadedFile(
            nombre,
            contenido if contenido is not None else self.pdf,
            content_type='application/pdf',
        )

    def _subir(self, nombre='historial.pdf', contenido=None):
        return self.client.post(
            self.url_subir,
            {'archivo': self._archivo_pdf(nombre, contenido)},
        )

    def test_alumno_puede_subir_pdf_y_se_guarda_hash_y_legacy(self):
        self.client.force_login(self.alumno)

        response = self._subir()

        self.assertRedirects(
            response,
            reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}),
            fetch_redirect_response=False,
        )
        version = TrayectoriaVersion.objects.get(alumno=self.alumno)
        self.assertTrue(version.is_active)
        self.assertRegex(
            version.original_filename,
            rf'^trayectoria_{self.alumno.matricula}_\d{{4}}-\d{{2}}-\d{{2}}T\d{{2}}-\d{{2}}\.pdf$',
        )
        self.assertTrue(version.archivo.name.rsplit('/', 1)[-1].startswith(f'trayectoria_{self.alumno.matricula}_'))
        self.assertEqual(version.size_bytes, len(self.pdf))
        self.assertEqual(version.sha256, hashlib.sha256(self.pdf).hexdigest())
        self.alumno.refresh_from_db()
        self.assertEqual(self.alumno.trayectoria.name, version.archivo.name)

    def test_solo_una_version_permanece_activa_al_subir_otra(self):
        self.client.force_login(self.alumno)
        self._subir('primera.pdf')
        primera = TrayectoriaVersion.objects.get(alumno=self.alumno)

        self._subir('segunda.pdf')

        primera.refresh_from_db()
        segunda = TrayectoriaVersion.objects.get(alumno=self.alumno, is_active=True)
        self.assertFalse(primera.is_active)
        self.assertTrue(segunda.original_filename.startswith(f'trayectoria_{self.alumno.matricula}_'))
        self.assertEqual(
            TrayectoriaVersion.objects.filter(alumno=self.alumno, is_active=True).count(),
            1,
        )

    def test_rechaza_archivo_con_extension_pdf_sin_firma_pdf(self):
        self.client.force_login(self.alumno)

        response = self._subir(contenido=b'no es un PDF')

        self.assertRedirects(
            response,
            reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}),
            fetch_redirect_response=False,
        )
        self.assertFalse(TrayectoriaVersion.objects.filter(alumno=self.alumno).exists())

    def test_alumno_no_puede_subir_archivo_a_otro_perfil(self):
        self.client.force_login(self.otro_alumno)

        response = self._subir()

        self.assertEqual(response.status_code, 403)
        self.assertFalse(TrayectoriaVersion.objects.filter(alumno=self.alumno).exists())

    def test_primera_carga_preserva_el_archivo_legado_en_el_historial(self):
        contenido_legado = b'%PDF-1.4\ntrayectoria anterior\n%%EOF'
        self.alumno.trayectoria.save(
            'legado.pdf',
            ContentFile(contenido_legado),
            save=True,
        )
        self.client.force_login(self.alumno)

        self._subir('actual.pdf')

        version_legada = TrayectoriaVersion.objects.get(
            alumno=self.alumno,
            original_filename='legado.pdf',
        )
        self.assertFalse(version_legada.is_active)
        self.assertEqual(
            version_legada.sha256,
            hashlib.sha256(contenido_legado).hexdigest(),
        )
        self.assertTrue(version_legada.archivo.storage.exists(version_legada.archivo.name))

    def test_solo_el_tutor_asignado_puede_consultar_el_pdf(self):
        self.client.force_login(self.alumno)
        self._subir()

        self.client.force_login(self.tutor)
        response = self.client.get(self.url_ver)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.assertEqual(b''.join(response.streaming_content), self.pdf)

        self.client.force_login(self.otro_tutor)
        response = self.client.get(self.url_ver)
        self.assertEqual(response.status_code, 403)

    def test_borrar_version_activa_restaura_la_anterior(self):
        self.client.force_login(self.alumno)
        self._subir('primera.pdf')
        primera = TrayectoriaVersion.objects.get(alumno=self.alumno)
        self._subir('segunda.pdf')
        segunda = TrayectoriaVersion.objects.get(alumno=self.alumno, is_active=True)

        response = self.client.post(reverse(
            'eliminar-version-trayectoria',
            kwargs={'pk': self.alumno.pk, 'version_id': segunda.pk},
        ))

        self.assertEqual(response.status_code, 302)
        primera.refresh_from_db()
        self.assertTrue(primera.is_active)
        self.assertFalse(TrayectoriaVersion.objects.filter(pk=segunda.pk).exists())
        self.alumno.refresh_from_db()
        self.assertEqual(self.alumno.trayectoria.name, primera.archivo.name)

    def test_perfil_del_alumno_muestra_historial_y_solo_su_formulario_de_carga(self):
        self.client.force_login(self.alumno)
        self._subir('historial.pdf')

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Historial académico')
        self.assertContains(response, f'trayectoria_{self.alumno.matricula}_')
        self.assertContains(response, 'Subir versión')
        self.assertContains(response, 'id="trayectoria-dialog"')
        self.assertContains(response, 'id="subir-trayectoria-dialog"')

        self.client.force_login(self.otro_alumno)
        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Subir versión')

    def _subir_versiones(self, cantidad):
        self.client.force_login(self.alumno)
        for numero in range(cantidad):
            self._subir('historial.pdf', self.pdf + f'\n% version {numero}'.encode())
        return self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

    def test_historial_muestra_cinco_versiones_y_pagina_el_resto_de_cinco_en_cinco(self):
        response = self._subir_versiones(12)

        self.assertContains(response, '12 versiones disponibles')
        self.assertContains(response, 'trayectoria-table is-paged')
        self.assertContains(response, 'class="trayectoria-extra-row"', count=7)
        self.assertContains(response, 'id="trayectoria-shown-count">5<')
        self.assertContains(response, 'de <strong>12</strong> versiones')
        self.assertContains(response, 'Mostrar 5 más')
        self.assertContains(response, 'id="trayectoria-show-less"')

    def test_historial_de_cinco_o_menos_no_muestra_controles_de_paginacion(self):
        response = self._subir_versiones(5)

        self.assertContains(response, '5 versiones disponibles')
        self.assertNotContains(response, 'trayectoria-table is-paged')
        self.assertNotContains(response, 'id="trayectoria-show-more"')
        self.assertNotContains(response, 'class="trayectoria-extra-row"')

    def test_tutor_asignado_ve_el_historial_sin_controles_de_carga(self):
        self.client.force_login(self.tutor)

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="trayectoria-dialog"')
        self.assertNotContains(response, 'id="subir-trayectoria-dialog"')
        self.assertContains(response, 'No hay una trayectoria académica activa para consultar.')

    def test_tutor_solo_ve_la_version_activa_mas_reciente(self):
        self.client.force_login(self.alumno)
        self._subir('anterior.pdf')
        version_anterior = TrayectoriaVersion.objects.get(alumno=self.alumno, is_active=True)
        self._subir('actual.pdf')
        version_activa = TrayectoriaVersion.objects.get(alumno=self.alumno, is_active=True)
        self.client.force_login(self.tutor)

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, version_activa.original_filename)
        self.assertNotContains(response, version_anterior.original_filename)
        self.assertNotContains(response, 'id="trayectoria-table"')
        self.assertNotContains(response, '7 versiones disponibles')
        self.assertNotContains(response, 'id="subir-trayectoria-dialog"')

        url_version_activa = f'{self.url_ver}?version_id={version_activa.pk}'
        url_version_anterior = f'{self.url_ver}?version_id={version_anterior.pk}'
        self.assertEqual(self.client.get(url_version_activa).status_code, 200)
        self.assertEqual(self.client.get(url_version_anterior).status_code, 404)

    def test_tutor_asignado_ve_metricas_y_estado_academico_en_perfil(self):
        tutoria_con_detalle = Tutoria.objects.create(
            alumno=self.alumno,
            tutor=self.tutor,
            tema=['INS'],
            fecha=timezone.now() - timedelta(days=1),
            asistencia=True,
            impacto_tutoria=3,
            estado_alumno_historico=self.alumno.estado,
            firma_documentos_beca=True,
            beca_otorgada='Beca de prueba',
            asesoria_especializada=True,
            observaciones='Descripción de asesoría',
            resultados_tutoria='Resultados de asesoría',
        )
        Tutoria.objects.create(
            alumno=self.alumno,
            tutor=self.tutor,
            tema=['INS'],
            fecha=timezone.now(),
            asistencia=False,
            impacto_tutoria=5,
            estado_alumno_historico=self.alumno.estado,
        )
        HistorialCambioTutoria.objects.create(
            tutoria=tutoria_con_detalle,
            correo_editor=self.tutor.email,
            cambios_realizados='Cambio de prueba',
        )
        self.client.force_login(self.tutor)

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_tutorias_alumno'], 2)
        self.assertEqual(response.context['total_tutorias_asistidas'], 1)
        self.assertEqual(response.context['promedio_impacto'], 4)
        self.assertEqual(
            response.context['estado_alumno_guardado'],
            self.alumno.get_estado_display(),
        )
        self.assertContains(response, 'Resumen de tutorías')
        self.assertContains(response, 'id="perfilTutoriasAccordion"')
        self.assertContains(response, 'Resumen por tema de solicitudes')
        self.assertContains(response, 'Últimas tutorías del alumno')
        self.assertContains(response, 'Asesorías especializadas registradas')
        self.assertContains(response, 'Becas registradas en tutorías')
        self.assertContains(response, 'Auditoría de cambios de tutorías')
        self.assertContains(response, 'Beca de prueba')
        self.assertContains(response, 'Resultados de asesoría')
        self.assertContains(response, 'Cambio de prueba')

    def test_perfil_considera_impactos_anteriores_a_las_ultimas_diez_tutorias(self):
        ahora = timezone.now()
        for dias_atras in range(10):
            Tutoria.objects.create(
                alumno=self.alumno,
                tutor=self.tutor,
                tema=['INS'],
                fecha=ahora - timedelta(days=dias_atras),
                impacto_tutoria=0,
            )
        Tutoria.objects.create(
            alumno=self.alumno,
            tutor=self.tutor,
            tema=['INS'],
            fecha=ahora - timedelta(days=10),
            impacto_tutoria=4,
        )
        self.client.force_login(self.tutor)

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_tutorias_alumno'], 11)
        self.assertEqual(response.context['promedio_impacto'], 4)

    def test_perfil_muestra_beca_antigua_sin_exigir_firma(self):
        ahora = timezone.now()
        tutoria_con_beca = Tutoria.objects.create(
            alumno=self.alumno,
            tutor=self.tutor,
            tema=['INS'],
            fecha=ahora - timedelta(days=11),
            firma_documentos_beca=False,
            beca_otorgada='Beca registrada anteriormente',
        )
        for dias_atras in range(10):
            Tutoria.objects.create(
                alumno=self.alumno,
                tutor=self.tutor,
                tema=['INS'],
                fecha=ahora - timedelta(days=dias_atras),
            )
        self.client.force_login(self.tutor)

        response = self.client.get(reverse('perfil-alumno', kwargs={'pk': self.alumno.pk}))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, tutoria_con_beca.beca_otorgada)
